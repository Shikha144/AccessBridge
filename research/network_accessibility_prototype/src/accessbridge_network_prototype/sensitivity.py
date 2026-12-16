from __future__ import annotations

import csv
import hashlib
import importlib.metadata
import json
import math
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import geopandas
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import networkx
import numpy
import osmnx
import pandas
import shapely
from accessbridge_network_prototype.analysis import (
    PROTOTYPE_VERSION,
    analyze_locations,
    canonical_json_bytes,
    prototype_root,
    sha256_file,
)

accessx_version = importlib.metadata.version("accessx")

FACILITY_SCENARIOS: dict[str, dict[str, Any]] = {
    "all_classes": {
        "label": "Permanent + Seasonal + Mobile",
        "included_location_types": ["Permanent", "Seasonal", "Mobile"],
    },
    "without_mobile": {
        "label": "Permanent + Seasonal",
        "included_location_types": ["Permanent", "Seasonal"],
    },
    "permanent_only": {
        "label": "Permanent only",
        "included_location_types": ["Permanent"],
    },
}
SNAP_THRESHOLDS_M = [250, 500, 1000, 2000]
BASELINE_SNAP_SETTINGS = {
    "origin_snap_distance_limit_m": 1000,
    "facility_snap_distance_limit_m": 500,
    "network_cost_cutoff_m": 100_000,
}
DISTANCE_FIELDS = {
    "network_path": "network_path_distance_m",
    "network_including_connectors": "network_distance_including_snap_connectors_m",
    "straight_line_same_destination": "straight_line_distance_to_same_facility_m",
}


def _validate_weights(values: Sequence[float], weights: Sequence[float]) -> None:
    if len(values) != len(weights):
        raise ValueError("Values and weights must have equal lengths")
    if not values:
        raise ValueError("At least one value is required")
    if any(not math.isfinite(float(value)) for value in values):
        raise ValueError("Values must be finite")
    if any(not math.isfinite(float(weight)) or float(weight) < 0 for weight in weights):
        raise ValueError("Weights must be finite and non-negative")
    if sum(weights) <= 0:
        raise ValueError("Weights must have a positive sum")


def weighted_quantile(
    values: Sequence[float],
    weights: Sequence[float],
    quantile: float,
) -> float:
    """Return the inverse weighted empirical CDF, with stable value ordering.

    The result is the smallest observed value whose cumulative non-negative
    weight is at least quantile * total weight. q=0 returns the minimum.
    """
    _validate_weights(values, weights)
    if not 0 <= quantile <= 1 or not math.isfinite(quantile):
        raise ValueError("Quantile must be a finite number in [0, 1]")
    ordered = sorted(
        ((float(value), float(weight)) for value, weight in zip(values, weights)),
        key=lambda pair: pair[0],
    )
    target = quantile * sum(weight for _, weight in ordered)
    cumulative = 0.0
    for value, weight in ordered:
        cumulative += weight
        if cumulative >= target:
            return value
    return ordered[-1][0]


def summarize_distribution(
    values: Sequence[float],
    weights: Sequence[float],
) -> dict[str, Any]:
    _validate_weights(values, weights)
    data = numpy.asarray(values, dtype=float)
    population_weights = numpy.asarray(weights, dtype=float)
    weight_sum = float(population_weights.sum())
    return {
        "n": int(data.size),
        "population_weight_sum": int(weight_sum) if weight_sum.is_integer() else weight_sum,
        "unweighted": {
            "minimum": float(data.min()),
            "p25": float(numpy.quantile(data, 0.25, method="linear")),
            "median": float(numpy.quantile(data, 0.50, method="linear")),
            "p75": float(numpy.quantile(data, 0.75, method="linear")),
            "maximum": float(data.max()),
            "mean": float(data.mean()),
        },
        "population_weighted": {
            "minimum": float(data.min()),
            "p25": weighted_quantile(values, weights, 0.25),
            "median": weighted_quantile(values, weights, 0.50),
            "p75": weighted_quantile(values, weights, 0.75),
            "maximum": float(data.max()),
            "mean": float(numpy.average(data, weights=population_weights)),
        },
    }


def scenario_run_id(
    scenario_type: str,
    scenario_name: str,
    configuration: Mapping[str, Any],
    input_checksums: Mapping[str, str],
    code_checksum: str,
    dependency_lock_checksum: str,
) -> str:
    identity = {
        "scenario_type": scenario_type,
        "scenario_name": scenario_name,
        "configuration": configuration,
        "input_checksums": input_checksums,
        "analysis_code_sha256": code_checksum,
        "dependency_lock_sha256": dependency_lock_checksum,
    }
    return hashlib.sha256(canonical_json_bytes(identity)).hexdigest()[:20]


def _subset_facilities(
    facilities: Sequence[Mapping[str, Any]],
    included_types: Iterable[str],
) -> list[dict[str, Any]]:
    allowed = set(included_types)
    selected = [
        dict(facility)
        for facility in facilities
        if facility["location_type"] in allowed
    ]
    if not selected:
        raise ValueError(f"Facility selection is empty for location types {sorted(allowed)}")
    if len({facility["facility_id"] for facility in selected}) != len(selected):
        raise ValueError("Facility identifiers are not unique after class filtering")
    return selected


def _location_type_counts(facilities: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    counts = Counter(facility["location_type"] for facility in facilities)
    return {name: counts.get(name, 0) for name in ("Permanent", "Seasonal", "Mobile")}


def _scenario_metrics(
    analysis: Mapping[str, Any],
    demand_locations: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    summary = analysis["summary"]
    reachable = [
        row for row in analysis["origin_results"] if row["network_status"] == "reachable"
    ]
    if reachable:
        weights = [row["population_estimate"] for row in reachable]
        distance_distributions = {
            key: summarize_distribution(
                [row[field] for row in reachable],
                weights,
            )
            for key, field in DISTANCE_FIELDS.items()
        }
    else:
        distance_distributions = {key: None for key in DISTANCE_FIELDS}

    by_zcta = {row["zcta5"]: row for row in analysis["origin_results"]}
    demand_by_zcta = {str(row["zcta5"]): row for row in demand_locations}
    weighted_straight = summary["population_weighted_straight_line_same_destination_m"]
    weighted_total = summary[
        "population_weighted_network_distance_including_snap_connectors_m"
    ]
    return {
        "summary": {
            **summary,
            "snapped_but_unreachable_origin_count": summary[
                "unreachable_within_cost_cutoff_count"
            ],
        },
        "distributions": distance_distributions,
        "reachable_population_weight_sum": sum(
            demand_by_zcta[zcta]["population_estimate"]
            for zcta, result in by_zcta.items()
            if result["network_status"] == "reachable"
        ),
        "weighted_network_to_straight_line_ratio": (
            weighted_total / weighted_straight
            if weighted_total is not None and weighted_straight
            else None
        ),
        "weighted_distance_change_from_baseline": {},
    }


def _zcta_rows(
    scenario_name: str,
    scenario_id: str,
    analysis: Mapping[str, Any],
) -> list[dict[str, Any]]:
    result_rows = []
    for row in analysis["origin_results"]:
        network_distance = row.get("network_distance_including_snap_connectors_m")
        straight_distance = row.get("straight_line_distance_to_same_facility_m")
        difference = (
            network_distance - straight_distance
            if network_distance is not None and straight_distance is not None
            else None
        )
        result_rows.append(
            {
                "scenario": scenario_name,
                "scenario_run_id": scenario_id,
                "zcta5": row["zcta5"],
                "population_estimate": row["population_estimate"],
                "network_status": row["network_status"],
                "selected_nearest_facility_id": row.get("network_nearest_facility_id"),
                "straight_line_nearest_facility_id": row[
                    "straight_line_nearest_facility_id"
                ],
                "straight_line_distance_to_selected_facility_m": straight_distance,
                "network_path_distance_m": row.get("network_path_distance_m"),
                "origin_snap_connector_m": row.get("origin_snap_distance_m"),
                "facility_snap_connector_m": row.get("facility_snap_distance_m"),
                "snap_connector_contribution_m": row.get("snap_connector_distance_m"),
                "network_distance_including_connectors_m": network_distance,
                "difference_network_minus_straight_line_m": difference,
                "absolute_difference_m": abs(difference) if difference is not None else None,
                "network_to_straight_line_ratio": (
                    network_distance / straight_distance
                    if network_distance is not None and straight_distance
                    else None
                ),
                "relative_excess_pct": (
                    100 * difference / straight_distance
                    if difference is not None and straight_distance
                    else None
                ),
            }
        )
    return result_rows


def _facility_scenario_row(
    name: str,
    details: Mapping[str, Any],
    selected_facilities: Sequence[Mapping[str, Any]],
    analysis: Mapping[str, Any],
    metrics: Mapping[str, Any],
    baseline_metrics: Mapping[str, Any] | None,
    scenario_id: str,
) -> dict[str, Any]:
    summary = metrics["summary"]
    snap_by_id = {row["facility_id"]: row for row in analysis["facility_snap_audit"]}
    snapped_counts = Counter(
        facility["location_type"]
        for facility in selected_facilities
        if snap_by_id[facility["facility_id"]]["snap_status"] == "snapped"
    )
    failed_counts = Counter(
        facility["location_type"]
        for facility in selected_facilities
        if snap_by_id[facility["facility_id"]]["snap_status"] != "snapped"
    )
    row: dict[str, Any] = {
        "scenario": name,
        "label": details["label"],
        "scenario_run_id": scenario_id,
        "included_location_types": "+".join(details["included_location_types"]),
        "eligible_facilities": len(selected_facilities),
        "eligible_permanent": _location_type_counts(selected_facilities)["Permanent"],
        "eligible_seasonal": _location_type_counts(selected_facilities)["Seasonal"],
        "eligible_mobile": _location_type_counts(selected_facilities)["Mobile"],
        "snapped_facilities": summary["facility_snap_succeeded_count"],
        "failed_facility_snaps": summary["facility_snap_failed_count"],
        "snapped_permanent": snapped_counts["Permanent"],
        "snapped_seasonal": snapped_counts["Seasonal"],
        "snapped_mobile": snapped_counts["Mobile"],
        "failed_permanent_snaps": failed_counts["Permanent"],
        "failed_seasonal_snaps": failed_counts["Seasonal"],
        "failed_mobile_snaps": failed_counts["Mobile"],
        "reachable_origins": summary["reachable_origin_count"],
        "unreachable_origins": summary["snapped_but_unreachable_origin_count"],
        "origin_snap_failures": summary["origin_snap_failed_count"],
        "reachable_population_estimate": summary["reachable_population_estimate"],
        "total_population_estimate": summary["total_population_estimate"],
        "population_weighted_network_path_distance_m": summary[
            "population_weighted_network_path_distance_m"
        ],
        "population_weighted_network_including_connectors_m": summary[
            "population_weighted_network_distance_including_snap_connectors_m"
        ],
        "population_weighted_straight_line_same_destination_m": summary[
            "population_weighted_straight_line_same_destination_m"
        ],
        "network_to_straight_line_ratio": metrics[
            "weighted_network_to_straight_line_ratio"
        ],
    }
    if baseline_metrics is not None:
        baseline = baseline_metrics["summary"]
        for key in (
            "population_weighted_network_path_distance_m",
            "population_weighted_network_distance_including_snap_connectors_m",
            "population_weighted_straight_line_same_destination_m",
        ):
            output_key = {
                "population_weighted_network_distance_including_snap_connectors_m":
                    "population_weighted_network_including_connectors_m",
            }.get(key, key)
            row[f"change_{output_key}_vs_baseline_m"] = (
                summary[key] - baseline[key]
                if summary[key] is not None and baseline[key] is not None
                else None
            )
        base_ratio = baseline_metrics["weighted_network_to_straight_line_ratio"]
        current_ratio = metrics["weighted_network_to_straight_line_ratio"]
        row["change_network_to_straight_line_ratio_vs_baseline"] = (
            current_ratio - base_ratio
            if current_ratio is not None and base_ratio is not None
            else None
        )
        row["change_reachable_origins_vs_baseline"] = (
            summary["reachable_origin_count"] - baseline["reachable_origin_count"]
        )
        row["change_reachable_population_vs_baseline"] = (
            summary["reachable_population_estimate"]
            - baseline["reachable_population_estimate"]
        )
    return row


def _threshold_scenario_row(
    configuration_name: str,
    origin_limit: int,
    facility_limit: int,
    analysis: Mapping[str, Any],
    metrics: Mapping[str, Any],
    scenario_id: str,
) -> dict[str, Any]:
    summary = metrics["summary"]
    return {
        "configuration": configuration_name,
        "scenario_run_id": scenario_id,
        "origin_count": summary["origin_count"],
        "origin_snap_limit_m": origin_limit,
        "facility_snap_limit_m": facility_limit,
        "origin_snap_successes": (
            summary["origin_count"] - summary["origin_snap_failed_count"]
        ),
        "origin_snap_failures": summary["origin_snap_failed_count"],
        "facility_snap_successes": summary["facility_snap_succeeded_count"],
        "facility_snap_failures": summary["facility_snap_failed_count"],
        "reachable_origins": summary["reachable_origin_count"],
        "reachable_population_estimate": summary["reachable_population_estimate"],
        "total_population_estimate": summary["total_population_estimate"],
        "snapped_but_unreachable_origins": summary[
            "snapped_but_unreachable_origin_count"
        ],
        "population_weighted_network_path_distance_m": summary[
            "population_weighted_network_path_distance_m"
        ],
        "population_weighted_network_including_connectors_m": summary[
            "population_weighted_network_distance_including_snap_connectors_m"
        ],
        "population_weighted_straight_line_same_destination_m": summary[
            "population_weighted_straight_line_same_destination_m"
        ],
        "network_to_straight_line_ratio": metrics[
            "weighted_network_to_straight_line_ratio"
        ],
    }


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    if not rows:
        raise ValueError(f"Refusing to write an empty CSV: {path}")
    fieldnames = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def _format_km(value: Any, signed: bool = False) -> str:
    if value is None:
        return "n/a"
    return f"{float(value) / 1000:+.3f}" if signed else f"{float(value) / 1000:.3f}"


def _plot_facility_scenarios(
    output_path: Path,
    scenario_rows: Sequence[Mapping[str, Any]],
) -> None:
    labels = [str(row["label"]) for row in scenario_rows]
    means = [
        (
            float(row["population_weighted_network_including_connectors_m"]) / 1000
            if row["population_weighted_network_including_connectors_m"] is not None
            else numpy.nan
        )
        for row in scenario_rows
    ]
    straight = [
        (
            float(row["population_weighted_straight_line_same_destination_m"]) / 1000
            if row["population_weighted_straight_line_same_destination_m"] is not None
            else numpy.nan
        )
        for row in scenario_rows
    ]
    counts = [int(row["eligible_facilities"]) for row in scenario_rows]
    y = numpy.arange(len(labels))
    height = 0.36
    fig, axis = plt.subplots(figsize=(12.5, 6.6))
    network_bars = axis.barh(
        y - height / 2,
        means,
        height,
        color="#0072B2",
        label="Network + snap connectors",
    )
    line_bars = axis.barh(
        y + height / 2,
        straight,
        height,
        color="#E69F00",
        label="Straight-line to same selected facility",
    )
    axis.set_yticks(y, labels)
    axis.invert_yaxis()
    axis.set_xlabel("Population-weighted mean distance (km)", labelpad=8)
    axis.set_title("Facility-class sensitivity: distance by eligible HRSA site set")
    finite_distances = [value for value in means + straight if numpy.isfinite(value)]
    axis.set_xlim(left=0, right=max(finite_distances) * 1.24 if finite_distances else 1)
    axis.grid(axis="x", color="#D9D9D9", linewidth=0.7)
    axis.set_axisbelow(True)
    axis.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.17),
        ncol=2,
        frameon=False,
    )
    for bars in (network_bars, line_bars):
        for bar in bars:
            if numpy.isfinite(bar.get_width()):
                axis.text(
                    bar.get_width() + 0.02,
                    bar.get_y() + bar.get_height() / 2,
                    f"{bar.get_width():.2f}",
                    va="center",
                    fontsize=9,
                )
    if not finite_distances:
        axis.text(
            0.5,
            0.5,
            "No reachable ZCTAs in these scenarios",
            transform=axis.transAxes,
            ha="center",
            va="center",
        )
    for index, count in enumerate(counts):
        axis.text(
            axis.get_xlim()[1] * 0.96,
            index,
            f"{count} facilities",
            ha="right",
            va="center",
            fontsize=9,
            color="#333333",
        )
    fig.text(
        0.5,
        0.015,
        "Distances use reachable ZCTAs only; bars show distance, not time or service availability.",
        fontsize=9,
        color="#333333",
        ha="center",
    )
    fig.subplots_adjust(left=0.36, right=0.98, top=0.88, bottom=0.26)
    fig.savefig(output_path, dpi=220, metadata={"Title": "Facility-class sensitivity"})
    plt.close(fig)


def _plot_snap_thresholds(
    output_path: Path,
    threshold_rows: Sequence[Mapping[str, Any]],
) -> None:
    origin_rows = [row for row in threshold_rows if row["configuration"].startswith("origin_")]
    facility_rows = [
        row for row in threshold_rows if row["configuration"].startswith("facility_")
    ]
    fig, axes = plt.subplots(1, 2, figsize=(13.5, 6.5))
    all_distances: list[float] = []
    legends: tuple[list[Any], list[str]] | None = None

    for axis, rows, x_field, title, fixed_note in (
        (
            axes[0],
            origin_rows,
            "origin_snap_limit_m",
            "Origin snap limit varied",
            "Facility snap limit fixed at 500 m",
        ),
        (
            axes[1],
            facility_rows,
            "facility_snap_limit_m",
            "Facility snap limit varied",
            "Origin snap limit fixed at 1,000 m",
        ),
    ):
        rows = sorted(rows, key=lambda row: row[x_field])
        x = [int(row[x_field]) for row in rows]
        distance = [
            (
                row["population_weighted_network_including_connectors_m"] / 1000
                if row["population_weighted_network_including_connectors_m"] is not None
                else numpy.nan
            )
            for row in rows
        ]
        all_distances.extend(value for value in distance if numpy.isfinite(value))
        reachable = [int(row["reachable_origins"]) for row in rows]
        axis.plot(
            x,
            distance,
            marker="o",
            markersize=7,
            color="#0072B2",
            linewidth=2,
            label="Weighted network + connector distance",
        )
        axis.set_xscale("log", base=2)
        axis.set_xticks(x, [f"{value:,}" for value in x])
        axis.set_xlabel("Maximum snap distance (m)")
        axis.set_ylabel("Population-weighted distance (km)", color="#0072B2")
        axis.tick_params(axis="y", labelcolor="#0072B2")
        axis.set_title(f"{title}\n{fixed_note}")
        axis.grid(color="#D9D9D9", linewidth=0.7)
        if all(not numpy.isfinite(value) for value in distance):
            axis.text(
                0.5,
                0.55,
                "No reachable origins for these thresholds",
                transform=axis.transAxes,
                ha="center",
                va="center",
            )
        right_axis = axis.twinx()
        right_axis.plot(
            x,
            reachable,
            marker="s",
            markersize=6,
            color="#D55E00",
            linestyle="--",
            linewidth=1.8,
            label="Reachable origins",
        )
        origin_count = max(int(row["origin_count"]) for row in rows)
        right_axis.set_ylabel(f"Reachable origins (of {origin_count})", color="#D55E00")
        right_axis.set_ylim(0, max(origin_count + 1, 1))
        right_axis.set_yticks(sorted(set([0, origin_count // 2, origin_count])))
        right_axis.tick_params(axis="y", labelcolor="#D55E00")
        if legends is None:
            lines, labels = axis.get_legend_handles_labels()
            right_lines, right_labels = right_axis.get_legend_handles_labels()
            legends = (lines + right_lines, labels + right_labels)

    fig.suptitle("Snapping-threshold sensitivity (axes show separate limits)", fontsize=14)
    if all_distances:
        shared_upper = max(all_distances) * 1.08
        for axis in axes:
            axis.set_ylim(0, shared_upper)
    if legends is not None:
        fig.legend(
            legends[0],
            legends[1],
            loc="lower center",
            bbox_to_anchor=(0.5, 0.075),
            ncol=2,
            frameon=False,
        )
    fig.text(
        0.5,
        0.015,
        "Each sweep changes one threshold only. Wider snap limits can add off-network distance; they do not represent better access.",
        fontsize=9,
        color="#333333",
        ha="center",
    )
    fig.subplots_adjust(left=0.09, right=0.91, top=0.82, bottom=0.23, wspace=0.38)
    fig.savefig(output_path, dpi=220, metadata={"Title": "Snapping threshold sensitivity"})
    plt.close(fig)


def _plot_zcta_distances(
    output_path: Path,
    zcta_rows: Sequence[Mapping[str, Any]],
) -> None:
    rows = [
        row
        for row in zcta_rows
        if row["scenario"] == "all_classes" and row["network_status"] == "reachable"
    ]
    straight = [
        float(row["straight_line_distance_to_selected_facility_m"]) / 1000
        for row in rows
    ]
    network = [
        float(row["network_distance_including_connectors_m"]) / 1000 for row in rows
    ]
    population = [float(row["population_estimate"]) for row in rows]
    fig, axis = plt.subplots(figsize=(7.8, 7.2), constrained_layout=True)
    if not rows:
        axis.text(
            0.5,
            0.5,
            "No reachable origins in the baseline scenario",
            transform=axis.transAxes,
            ha="center",
            va="center",
        )
        axis.set_axis_off()
        fig.savefig(output_path, dpi=220, metadata={"Title": "ZCTA network and straight-line distances"})
        plt.close(fig)
        return
    scatter = axis.scatter(
        straight,
        network,
        c=population,
        cmap="viridis",
        s=42,
        edgecolors="#222222",
        linewidths=0.4,
        alpha=0.9,
    )
    maximum = max(straight + network) * 1.05
    axis.plot(
        [0, maximum],
        [0, maximum],
        color="#666666",
        linestyle="--",
        linewidth=1.2,
        label="Equal distances",
    )
    axis.set_xlim(0, maximum)
    axis.set_ylim(0, maximum)
    axis.set_aspect("equal", adjustable="box")
    axis.set_xlabel("Straight-line distance to network-selected facility (km)")
    axis.set_ylabel("Network distance including snap connectors (km)")
    axis.set_title("ZCTA distances: same origin and selected destination")
    axis.grid(color="#E0E0E0", linewidth=0.6)
    axis.legend(loc="upper left", frameon=False)
    colorbar = fig.colorbar(scatter, ax=axis)
    colorbar.set_label("ZCTA population estimate (people)")
    fig.text(
        0.01,
        0.005,
        "Each point is a ZCTA aggregate; this is not an individual-level access estimate.",
        fontsize=9,
        color="#333333",
    )
    fig.savefig(output_path, dpi=220, metadata={"Title": "ZCTA network and straight-line distances"})
    plt.close(fig)


def _write_report(
    path: Path,
    document: Mapping[str, Any],
    facility_rows: Sequence[Mapping[str, Any]],
    threshold_rows: Sequence[Mapping[str, Any]],
    zcta_rows: Sequence[Mapping[str, Any]],
) -> None:
    lines = [
        "# Lucas County network accessibility sensitivity analysis",
        "",
        f"- **Analysis run ID:** `{document['analysis_run_id']}`",
        f"- **Execution time (UTC):** `{document['generated_utc']}`",
        "- **Study area:** Lucas County, Ohio (FIPS 39095), 26 ZCTAs",
        "- **Distance units:** meters in machine-readable outputs; kilometers in summary tables",
        f"- **AccessX:** `{document['software']['accessx_version']}` "
        f"at commit `{document['software']['accessx_commit']}`",
        f"- **Network graph:** `{document['input_provenance']['network']['graph_version']}` "
        f"(`{document['input_provenance']['network']['graph_id']}`)",
        "",
        "Distances describe a directed motor-vehicle shortest path by OSM edge length, not travel time or realized healthcare access.",
        "",
        "## Baseline and facility-class sensitivity",
        "",
        "All scenarios apply the same Active + FQHC + current `Service Site` + Lucas County filters. Look-Alikes are excluded. Facility records are counted and routed independently by BPHC identifier, including records with shared coordinates. Classes do not imply capacity, hours, or availability.",
        "",
        "| Facility scenario | Eligible (Permanent / Seasonal / Mobile) | Snapped / failed | Reachable / snapped-unreachable origins | Weighted path (km) | Weighted network + connectors (km) | Weighted straight line to selected site (km) | Network / straight-line | Δ network + connectors vs baseline (km) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in facility_rows:
        delta = row.get("change_population_weighted_network_including_connectors_m_vs_baseline_m")
        ratio = row["network_to_straight_line_ratio"]
        ratio_text = f"{ratio:.3f}x" if ratio is not None else "n/a"
        lines.append(
            f"| {row['label']} | {row['eligible_permanent']} / {row['eligible_seasonal']} / "
            f"{row['eligible_mobile']} ({row['eligible_facilities']}) | "
            f"{row['snapped_facilities']} / {row['failed_facility_snaps']} | "
            f"{row['reachable_origins']} / {row['unreachable_origins']} "
            f"({row['origin_snap_failures']} origin snap failures) | "
            f"{_format_km(row['population_weighted_network_path_distance_m'])} | "
            f"{_format_km(row['population_weighted_network_including_connectors_m'])} | "
            f"{_format_km(row['population_weighted_straight_line_same_destination_m'])} | "
            f"{ratio_text} | "
            f"{_format_km(delta, signed=True)} |"
        )

    lines.extend(
        [
            "",
            "### Distributional summaries",
            "",
            "Percentiles and means are calculated over reachable ZCTAs only. Unweighted quantiles use NumPy's linear interpolation. Population-weighted percentiles use the inverse weighted empirical CDF: sort observed distances and choose the first value whose cumulative ACS population weight reaches the requested fraction of total reachable weight. Weighted means are arithmetic means weighted by ACS total-population estimates. These describe ZCTA-level distance distributions, not within-ZCTA individuals.",
            "",
            "| Scenario | Measure | n | Population weight sum | Min (km) | P25 (km) | Median (km) | P75 (km) | Max (km) | Mean (km) |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for scenario_name, scenario in document["facility_scenarios"].items():
        for metric, distribution in scenario["distributions"].items():
            if distribution is None:
                continue
            for weighting in ("unweighted", "population_weighted"):
                stats = distribution[weighting]
                display_metric = metric.replace("_", " ")
                lines.append(
                    f"| {scenario['label']} | {display_metric}; {weighting.replace('_', ' ')} | "
                    f"{distribution['n']} | {distribution['population_weight_sum']:,} | "
                    f"{stats['minimum'] / 1000:.3f} | "
                    f"{stats['p25'] / 1000:.3f} | {stats['median'] / 1000:.3f} | "
                    f"{stats['p75'] / 1000:.3f} | {stats['maximum'] / 1000:.3f} | "
                    f"{stats['mean'] / 1000:.3f} |"
                )

    lines.extend(
        [
            "",
            "## Snapping-threshold sensitivity",
            "",
            "Threshold sweeps change one limit at a time: origin limits vary with the facility limit held at 500 m; facility limits vary with the origin limit held at 1,000 m. Origin and facility thresholds are not interchangeable. Distances include the snap connectors created by the selected thresholds.",
            "",
            "| Configuration | Origin limit (m) | Facility limit (m) | Origin snaps / failures | Facility snaps / failures | Reachable / snapped-unreachable origins | Reachable population / total | Weighted path (km) | Weighted network + connectors (km) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in threshold_rows:
        lines.append(
            f"| {row['configuration']} | {row['origin_snap_limit_m']:,} | "
            f"{row['facility_snap_limit_m']:,} | {row['origin_snap_successes']} / "
            f"{row['origin_snap_failures']} | {row['facility_snap_successes']} / "
            f"{row['facility_snap_failures']} | {row['reachable_origins']} / "
            f"{row['snapped_but_unreachable_origins']} | "
            f"{row['reachable_population_estimate']:,} / "
            f"{row['total_population_estimate']:,} | "
            f"{_format_km(row['population_weighted_network_path_distance_m'])} | "
            f"{_format_km(row['population_weighted_network_including_connectors_m'])} |"
        )

    lines.extend(
        [
            "",
            "### Practical interpretation",
            "",
            "- A smaller limit rejects origins or facilities farther from a graph node; these are reported as failed snaps rather than routed using a hidden fallback.",
            "- A larger limit may allow more features to snap, but can add a longer straight connector to a road node and may attach a point to a geographically near but functionally unsuitable road. It is not necessarily a better assumption.",
            "- The distance-weighted results may change when a facility is excluded or a snapped destination changes. No facility class is assigned an availability or capacity weight.",
            "",
            "## ZCTA-level comparison",
            "",
            "The CSV includes all ZCTAs for every facility-class scenario. The comparison is network distance including origin/facility snap connectors minus Haversine distance to that same network-selected facility. Relative excess is difference divided by that straight-line distance; small denominators can produce large ratios.",
            "",
            "| Scenario | Largest absolute difference | Largest relative ratio |",
            "|---|---|---|",
        ]
    )
    for scenario_name, scenario in document["facility_scenarios"].items():
        rows = [
            row
            for row in zcta_rows
            if row["scenario"] == scenario_name
            and row["network_status"] == "reachable"
            and row["absolute_difference_m"] is not None
            and row["network_to_straight_line_ratio"] is not None
        ]
        if rows:
            largest_absolute = max(rows, key=lambda row: row["absolute_difference_m"])
            largest_relative = max(rows, key=lambda row: row["network_to_straight_line_ratio"])
            lines.append(
                f"| {scenario['label']} | {largest_absolute['zcta5']}: "
                f"{largest_absolute['absolute_difference_m'] / 1000:.3f} km "
                f"(network {largest_absolute['network_distance_including_connectors_m'] / 1000:.3f} km; "
                f"straight {largest_absolute['straight_line_distance_to_selected_facility_m'] / 1000:.3f} km) | "
                f"{largest_relative['zcta5']}: {largest_relative['network_to_straight_line_ratio']:.2f}x "
                f"(straight {largest_relative['straight_line_distance_to_selected_facility_m'] / 1000:.3f} km) |"
            )
        else:
            lines.append(f"| {scenario['label']} | No reachable ZCTAs | No reachable ZCTAs |")

    lines.extend(
        [
            "",
            "### Figures and captions",
            "",
            "1. `facility_scenario_distances.png` compares population-weighted network distance including connectors with straight-line distance to the same network-selected facility. Values and units are printed on each bar; the distance axis starts at zero.",
            "2. `snap_threshold_sensitivity.png` shows separate origin and facility threshold sweeps. The fixed threshold is stated in each panel; distance and reachable-origin series use labeled axes and distinct marker shapes.",
            "3. `zcta_distance_scatter.png` compares the two distances for each baseline ZCTA. The diagonal is equal distance; color denotes ZCTA population estimate, not individual access.",
            "",
            "## Reproducibility and limitations",
            "",
            f"The top-level analysis ID is `{document['analysis_run_id']}`. Each scenario ID hashes its canonical configuration, all source/graph checksums, analysis-code checksum, and dependency-lock checksum. Execution time is recorded separately and does not affect identifiers. The provenance manifest lists checksums for every generated file.",
            "",
            "The graph is the existing local OSM archive; no OSM request is made by this analysis. The graph is a directed drive network weighted only by edge length. No travel-time conversion, road-speed assumption, capacity estimate, 2SFCA/E2SFCA, or causal interpretation is used. ACS estimates are for complete ZCTAs, and their margins of error are not propagated. These are ecological summaries; they do not establish an individual's route, service eligibility, appointment availability, operating schedule, or realized access.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def run_sensitivity_analysis(
    graph: Any,
    facilities: Sequence[Mapping[str, Any]],
    demand_locations: Sequence[Mapping[str, Any]],
    hrsa_provenance: Mapping[str, Any],
    acs_provenance: Mapping[str, Any],
    network_manifest: Mapping[str, Any],
    network_manifest_sha256: str,
    input_checksums: Mapping[str, str],
    output_dir: Path,
    preserved_baseline_paths: Mapping[str, Path] | None = None,
    baseline_reference_document: Mapping[str, Any] | None = None,
    generated_utc: str | None = None,
) -> tuple[dict[str, Any], Path]:
    """Run class and one-factor snap-threshold sensitivity using the archived graph."""
    generated_utc = generated_utc or datetime.now(timezone.utc).isoformat(
        timespec="microseconds"
    ).replace("+00:00", "Z")
    code_checksum = sha256_file(Path(__file__).with_name("analysis.py")) + ":" + sha256_file(
        Path(__file__)
    )
    lock_checksum = sha256_file(prototype_root() / "uv.lock")
    normalized_checksums = dict(sorted(input_checksums.items()))
    preserved_hashes = {
        name: sha256_file(path)
        for name, path in (preserved_baseline_paths or {}).items()
    }

    facility_results: dict[str, Any] = {}
    facility_rows: list[dict[str, Any]] = []
    zcta_rows: list[dict[str, Any]] = []
    for scenario_name, details in FACILITY_SCENARIOS.items():
        included = _subset_facilities(facilities, details["included_location_types"])
        configuration = {
            **details,
            "facility_filters": hrsa_provenance["classification"],
            "facility_count_by_type": _location_type_counts(included),
            "snap_settings": BASELINE_SNAP_SETTINGS,
        }
        run_id = scenario_run_id(
            "facility_class",
            scenario_name,
            configuration,
            normalized_checksums,
            code_checksum,
            lock_checksum,
        )
        analysis = analyze_locations(graph, included, list(demand_locations), BASELINE_SNAP_SETTINGS)
        metrics = _scenario_metrics(analysis, demand_locations)
        facility_results[scenario_name] = {
            "label": details["label"],
            "run_id": run_id,
            "configuration": configuration,
            "eligible_facility_count": len(included),
            "eligible_facility_counts_by_type": _location_type_counts(included),
            "summary": metrics["summary"],
            "distributions": metrics["distributions"],
            "weighted_network_to_straight_line_ratio": metrics[
                "weighted_network_to_straight_line_ratio"
            ],
            "origin_results": analysis["origin_results"],
            "facility_snap_audit": analysis["facility_snap_audit"],
        }
        facility_rows.append(
            _facility_scenario_row(
                scenario_name,
                details,
                included,
                analysis,
                metrics,
                None,
                run_id,
            )
        )
        zcta_rows.extend(_zcta_rows(scenario_name, run_id, analysis))

    baseline_scenario = facility_results["all_classes"]
    baseline_metrics = {
        "summary": baseline_scenario["summary"],
        "weighted_network_to_straight_line_ratio": baseline_scenario[
            "weighted_network_to_straight_line_ratio"
        ],
    }
    if baseline_reference_document is not None:
        published = baseline_reference_document["summary"]
        for field in (
            "population_weighted_network_path_distance_m",
            "population_weighted_network_distance_including_snap_connectors_m",
            "population_weighted_straight_line_same_destination_m",
        ):
            actual = baseline_metrics["summary"][field]
            expected = published[field]
            if not math.isclose(actual, expected, rel_tol=0, abs_tol=1e-7):
                raise ValueError(
                    f"Recomputed baseline differs from preserved output for {field}: "
                    f"expected {expected}, got {actual}"
                )
        if baseline_metrics["summary"]["reachable_origin_count"] != published[
            "reachable_origin_count"
        ]:
            raise ValueError(
                "Recomputed baseline reachable-origin count differs from preserved output"
            )
    for row in facility_rows:
        scenario = facility_results[row["scenario"]]
        metrics = {
            "summary": scenario["summary"],
            "weighted_network_to_straight_line_ratio": scenario[
                "weighted_network_to_straight_line_ratio"
            ],
        }
        updated = _facility_scenario_row(
            row["scenario"],
            FACILITY_SCENARIOS[row["scenario"]],
            _subset_facilities(
                facilities,
                FACILITY_SCENARIOS[row["scenario"]]["included_location_types"],
            ),
            {
                "summary": metrics["summary"],
                "facility_snap_audit": scenario["facility_snap_audit"],
            },
            metrics,
            baseline_metrics,
            scenario["run_id"],
        )
        row.clear()
        row.update(updated)

    threshold_results: dict[str, Any] = {}
    threshold_rows: list[dict[str, Any]] = []
    baseline_facilities = _subset_facilities(
        facilities, FACILITY_SCENARIOS["all_classes"]["included_location_types"]
    )
    threshold_configs: list[tuple[str, int, int]] = []
    for origin_limit in SNAP_THRESHOLDS_M:
        threshold_configs.append(
            (f"origin_{origin_limit}m_facility_fixed_500m", origin_limit, 500)
        )
    for facility_limit in SNAP_THRESHOLDS_M:
        threshold_configs.append(
            (f"facility_{facility_limit}m_origin_fixed_1000m", 1000, facility_limit)
        )

    for name, origin_limit, facility_limit in threshold_configs:
        settings = {
            "origin_snap_distance_limit_m": origin_limit,
            "facility_snap_distance_limit_m": facility_limit,
            "network_cost_cutoff_m": BASELINE_SNAP_SETTINGS["network_cost_cutoff_m"],
        }
        configuration = {
            "facility_scenario": "Permanent + Seasonal + Mobile",
            "origin_snap_distance_limit_m": origin_limit,
            "facility_snap_distance_limit_m": facility_limit,
            "network_cost_cutoff_m": settings["network_cost_cutoff_m"],
            "varied_parameter": (
                "origin_snap_distance_limit_m"
                if name.startswith("origin_")
                else "facility_snap_distance_limit_m"
            ),
            "other_threshold_held_at_baseline": (
                500 if name.startswith("origin_") else 1000
            ),
        }
        run_id = scenario_run_id(
            "snap_threshold",
            name,
            configuration,
            normalized_checksums,
            code_checksum,
            lock_checksum,
        )
        analysis = analyze_locations(graph, baseline_facilities, list(demand_locations), settings)
        metrics = _scenario_metrics(analysis, demand_locations)
        threshold_results[name] = {
            "run_id": run_id,
            "configuration": configuration,
            "summary": metrics["summary"],
            "weighted_network_to_straight_line_ratio": metrics[
                "weighted_network_to_straight_line_ratio"
            ],
            "facility_snap_audit": analysis["facility_snap_audit"],
            "origin_results": analysis["origin_results"],
        }
        threshold_rows.append(
            _threshold_scenario_row(
                name, origin_limit, facility_limit, analysis, metrics, run_id
            )
        )

    overall_configuration = {
        "facility_scenarios": FACILITY_SCENARIOS,
        "baseline_snap_settings": BASELINE_SNAP_SETTINGS,
        "origin_snap_thresholds_m": SNAP_THRESHOLDS_M,
        "facility_snap_thresholds_m": SNAP_THRESHOLDS_M,
        "threshold_design": "One-factor-at-a-time; vary origin limits holding facility limit at 500 m and facility limits holding origin limit at 1,000 m.",
        "weighted_percentile_definition": (
            "Inverse weighted empirical CDF: the smallest observed value whose cumulative "
            "non-negative population weight is at least q times total weight."
        ),
    }
    overall_id = scenario_run_id(
        "sensitivity_analysis",
        "lucas_county",
        overall_configuration,
        normalized_checksums,
        code_checksum,
        lock_checksum,
    )
    output_dir = output_dir / f"sensitivity-{overall_id}"
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite sensitivity outputs: {output_dir}")
    output_dir.mkdir(parents=True)

    scenario_document = {
        "schema_version": 1,
        "analysis_run_id": f"lucas-sensitivity-{overall_id}",
        "generated_utc": generated_utc,
        "study_area": {
            "name": "Lucas County, Ohio",
            "county_fips": "39095",
            "origin_count": len(demand_locations),
            "population_estimate_sum": sum(
                row["population_estimate"] for row in demand_locations
            ),
        },
        "facility_filters": hrsa_provenance["classification"],
        "software": {
            "prototype_version": PROTOTYPE_VERSION,
            "python_version": platform.python_version(),
            "accessx_version": accessx_version,
            "accessx_commit": network_manifest["software"]["accessx_upstream_commit"],
            "networkx_version": networkx.__version__,
            "geopandas_version": geopandas.__version__,
            "osmnx_version": osmnx.__version__,
            "pandas_version": pandas.__version__,
            "numpy_version": numpy.__version__,
            "shapely_version": shapely.__version__,
            "matplotlib_version": matplotlib.__version__,
            "analysis_code_sha256": code_checksum,
            "dependency_lock_sha256": lock_checksum,
        },
        "input_provenance": {
            "checksums": normalized_checksums,
            "hrsa": dict(hrsa_provenance),
            "acs": dict(acs_provenance),
            "network": {
                "graph_version": network_manifest["graph_version"],
                "graph_id": network_manifest["graph_id"],
                "manifest_sha256": network_manifest_sha256,
                "files": network_manifest["files"],
                "source": network_manifest["source"],
                "software": network_manifest["software"],
            },
        },
        "configuration": overall_configuration,
        "analysis_methods": {
            "routing": "AccessX compute_nearest_poi_cost; directed MultiDiGraph; edge weight OSM length in meters.",
            "origin_snapping": "Nearest graph node in projected meter CRS; accepted only at or below scenario-specific origin limit.",
            "facility_snapping": "Nearest graph node in projected meter CRS; accepted only at or below scenario-specific facility limit.",
            "snap_connector_distance": "Sum of Euclidean projected origin and destination distances to snapped nodes; disclosed separately and included in connector-inclusive totals.",
            "straight_line": "Haversine distance from each origin to the network-selected facility; Earth radius 6,371,008.8 meters.",
            "population_weighting": "ACS B01003 total resident estimates for complete ZCTAs; weighted mean is arithmetic population-weighted mean.",
            "unweighted_percentiles": "NumPy linear interpolation quantiles of reachable ZCTA distances.",
            "weighted_percentiles": overall_configuration["weighted_percentile_definition"],
            "unreachable_definition": "Origin snapped within its threshold but AccessX found no facility route within the 100,000 m network-cost cutoff.",
            "travel_time": "Not calculated.",
            "two_step_floating_catchment_area": "Not calculated.",
            "facility_capacity_or_availability_weights": "Not used; every retained HRSA record is treated as one destination without claims about capacity, hours, or availability.",
        },
        "baseline_reference": {
            "run_id": "lucas-network-919dc870fa3d04eb6f6d",
            "accessibility_results_sha256": input_checksums.get("original_baseline_results"),
            "comparison_report_sha256": input_checksums.get("original_baseline_report"),
            "preservation": "Original baseline artifacts are read-only inputs; sensitivity outputs are stored under a separate deterministic directory.",
        },
        "facility_scenarios": facility_results,
        "snapping_scenarios": threshold_results,
    }
    # Validate that all result objects are JSON-safe before writing any deliverable.
    canonical_json_bytes(scenario_document)
    _write_csv(output_dir / "facility_scenario_comparison.csv", facility_rows)
    _write_csv(output_dir / "snapping_threshold_comparison.csv", threshold_rows)
    _write_csv(output_dir / "zcta_scenario_comparison.csv", zcta_rows)
    _plot_facility_scenarios(output_dir / "facility_scenario_distances.png", facility_rows)
    _plot_snap_thresholds(output_dir / "snap_threshold_sensitivity.png", threshold_rows)
    _plot_zcta_distances(output_dir / "zcta_distance_scatter.png", zcta_rows)
    (output_dir / "scenario_results.json").write_text(
        json.dumps(scenario_document, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    _write_report(
        output_dir / "sensitivity_report.md",
        scenario_document,
        facility_rows,
        threshold_rows,
        zcta_rows,
    )

    for name, path in (preserved_baseline_paths or {}).items():
        if sha256_file(path) != preserved_hashes[name]:
            raise RuntimeError(
                f"Preserved baseline artifact changed during sensitivity run: {name}"
            )

    output_files = sorted(
        path for path in output_dir.iterdir() if path.is_file()
    )
    manifest = {
        "schema_version": 1,
        "analysis_run_id": scenario_document["analysis_run_id"],
        "generated_utc": generated_utc,
        "input_checksums": normalized_checksums,
        "software": scenario_document["software"],
        "scenario_run_ids": {
            "facility_class": {
                name: scenario["run_id"] for name, scenario in facility_results.items()
            },
            "snapping_threshold": {
                name: scenario["run_id"] for name, scenario in threshold_results.items()
            },
        },
        "outputs": {
            path.name: {
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            for path in output_files
        },
    }
    (output_dir / "provenance_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return scenario_document, output_dir
