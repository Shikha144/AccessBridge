from __future__ import annotations

import hashlib
import json
import math
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from accessbridge_network_prototype.advanced_accessibility import (
    ENGINE_VERSION,
    HANSEN_DECAY_SCALES_M,
    OPPORTUNITY_CUTOFFS_M,
    network_cost_matrix,
    summarize_network_opportunities,
    supported_measures,
)
from accessbridge_network_prototype.analysis import (
    canonical_json_bytes,
    default_input_dir,
    default_network_dir,
    default_output_dir,
    load_analysis_inputs,
    load_network_archive,
    sha256_file,
)
from accessbridge_network_prototype.sensitivity import FACILITY_SCENARIOS


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Cannot serialize output value {type(value).__name__}")


def _write_once(path: Path, payload: bytes) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite existing Engine v3 artifact: {path}")
    path.write_bytes(payload)


def _summarize_scenario(
    costs: Mapping[str, Mapping[str, float | None]],
    demands: list[dict[str, Any]],
    facilities: list[dict[str, Any]],
    label: str,
    origin_snaps: Mapping[str, Mapping[str, Any]],
    facility_snaps: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    population = {str(row["zcta5"]): float(row["population_estimate"]) for row in demands}
    facility_by_id = {str(row["facility_id"]): row for row in facilities}
    opportunity = summarize_network_opportunities(
        costs,
        population,
        {
            facility_id: str(facility["location_type"])
            for facility_id, facility in facility_by_id.items()
        },
    )
    rows = []
    for demand in demands:
        origin_id = str(demand["zcta5"])
        destinations = costs[origin_id]
        reachable = [
            (float(distance), facility_id)
            for facility_id, distance in destinations.items()
            if distance is not None
        ]
        nearest = min(reachable, key=lambda item: (item[0], item[1])) if reachable else None
        rows.append(
            {
                "zcta5": origin_id,
                "population_estimate_complete_zcta": int(demand["population_estimate"]),
                "population_margin_of_error": int(demand["population_margin_of_error"]),
                "network_status": opportunity["origin_results"][origin_id]["network_status"],
                "nearest_facility_id": nearest[1] if nearest else None,
                "nearest_facility_class": (
                    facility_by_id[nearest[1]]["location_type"] if nearest else None
                ),
                "nearest_network_path_distance_m": nearest[0] if nearest else None,
                **{
                    key: value
                    for key, value in opportunity["origin_results"][origin_id].items()
                    if key not in {"population_estimate_complete_zcta", "network_status"}
                },
                "origin_snap_status": origin_snaps[origin_id]["status"],
            }
        )
    return {
        "label": label,
        "eligible_facility_count": len(facilities),
        "eligible_facility_counts_by_type": dict(
            Counter(str(facility["location_type"]) for facility in facilities)
        ),
        "summary": opportunity["summary"],
        "origin_results": rows,
        "routing_diagnostics": {
            "origin_snap_failures": sum(
                details["status"] != "snapped" for details in origin_snaps.values()
            ),
            "origin_snapped_but_unreachable": sum(
                details["status"] == "snapped"
                and not any(distance is not None for distance in costs[origin_id].values())
                for origin_id, details in origin_snaps.items()
            ),
            "origin_reachable": sum(
                any(distance is not None for distance in costs[origin_id].values())
                for origin_id in costs
            ),
            "facility_snap_failures": sum(
                details["status"] != "snapped" for details in facility_snaps.values()
            ),
            "failed_facility_ids": sorted(
                facility_id
                for facility_id, details in facility_snaps.items()
                if details["status"] != "snapped"
            ),
        },
        "origin_snap_audit": {
            origin_id: {
                "status": details["status"],
                "connector_distance_m": details["connector_distance_m"],
                "warning": details["warning"],
                "connection_validation": details["connection_validation"],
            }
            for origin_id, details in origin_snaps.items()
        },
        "network_cost_matrix_m": {
            origin: dict(destinations) for origin, destinations in costs.items()
        },
    }


def _render_report(document: Mapping[str, Any]) -> str:
    lines = [
        "# Lucas County network accessibility Engine v3.0.0",
        "",
        f"- **Run ID:** `{document['run_id']}`",
        f"- **Generated UTC:** `{document['generated_utc']}`",
        f"- **Input graph:** `{document['provenance']['network_graph']['graph_version']}`",
        f"- **ZCTAs:** {document['study_area']['zcta_count']} complete units",
        f"- **ACS B01003 sum:** {document['study_area']['population_estimate_sum_complete_zctas']:,}; not Lucas County population",
        "",
        "## Implemented measures",
        "",
        "- Directed network path distance to every eligible facility record on the archived drive graph.",
        "- Cumulative facility-record opportunities within 2.5, 5, and 10 km of directed network path.",
        "- Hansen-style count-based potential access using exponential distance-decay scales of 2.5, 5, and 10 km.",
        "- Population-weighted summaries use complete-ZCTA ACS B01003 counts. The ZCTAs are demand-point proxies.",
        "- Zero-opportunity counts flag distance-based gaps at stated cutoffs; they are not an underserved-area determination.",
        "",
        "Facility records are individual opportunities, not capacity. Mobile and Seasonal classification does not establish a service date or availability. Network path distance excludes the straight-line origin/facility snap connectors; these connectors remain unverified.",
        "",
        "## Scenario summaries",
        "",
        "| Facility scenario | Sites | Weighted sites within 2.5 km | Within 5 km | Within 10 km | Hansen count potential (5 km scale) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for scenario in document["facility_scenarios"].values():
        summary = scenario["summary"]
        counts = summary["population_weighted_facility_opportunities_within_m"]
        hansen = summary["population_weighted_hansen_count_potential"]
        lines.append(
            f"| {scenario['label']} | {scenario['eligible_facility_count']} | "
            f"{counts['2500']:.3f} | {counts['5000']:.3f} | {counts['10000']:.3f} | "
            f"{hansen['5000']:.3f} |"
        )
    lines.extend(["", "## Unsupported measures and data limits", ""])
    for name, entry in document["measure_support"].items():
        if isinstance(entry, dict) and entry.get("status", "").startswith("unsupported"):
            lines.append(f"- **{name}:** {entry['reason']}")
    lines.extend(
        [
            "- **Travel-time isochrones:** not produced. No complete, validated edge travel-time profile is archived; posted speed limits are not treated as actual travel speeds.",
            "- **Walking/cycling:** not produced. A motor-vehicle graph is not substituted for mode-specific networks.",
            "- **2SFCA/E2SFCA:** executable mathematical kernels are included, but not applied to Lucas County. Current HRSA records do not supply defensible capacity, and current ACS B01003 is not service-specific demand. Use of facility record count as capacity is prohibited.",
            "- **Underserved classification:** not produced. A distance-based gap at an exploratory cutoff is not a validated healthcare-underservice threshold.",
            "- **CDC PLACES:** retained as separate Phase 2 context; modeled prevalence is not a count of healthcare demand.",
            "- Network-derived distances do not establish realized access, travel time, appointment access, affordability, facility capacity, utilization, or service availability.",
            "",
        ]
    )
    return "\n".join(lines)


def run_engine_v3(
    input_dir: Path | None = None,
    network_dir: Path | None = None,
    output_root: Path | None = None,
    origin_snap_limit_m: float = 1000,
    facility_snap_limit_m: float = 500,
    network_cutoff_m: float = 100_000,
) -> tuple[dict[str, Any], Path]:
    input_dir = input_dir or default_input_dir()
    network_dir = network_dir or default_network_dir()
    output_root = output_root or (default_output_dir() / "engine_v3")
    facilities, hrsa_provenance, demands, acs_provenance = load_analysis_inputs(input_dir)
    graph, network_manifest, network_manifest_hash = load_network_archive(network_dir)

    input_checksums = {
        "hrsa_source": hrsa_provenance["sha256"],
        "hrsa_manifest": sha256_file(input_dir / "hrsa_source_manifest.json"),
        "acs_source": acs_provenance["sha256"],
        "acs_manifest": sha256_file(input_dir / "acs_source_manifest.json"),
        "demand_locations": acs_provenance["demand_locations_sha256"],
        "network_manifest": network_manifest_hash,
        **{
            f"network_graph:{name}": detail["sha256"]
            for name, detail in sorted(network_manifest["files"].items())
        },
        "analysis_code": sha256_file(Path(__file__)),
        "advanced_methods_code": sha256_file(Path(__file__).with_name("advanced_accessibility.py")),
        "network_pipeline_code": sha256_file(
            Path(__file__).parent / "engine_v2" / "pipeline.py"
        ),
        "scenario_definitions_code": sha256_file(Path(__file__).with_name("sensitivity.py")),
        "input_validation_code": sha256_file(Path(__file__).with_name("analysis.py")),
        "cli_code": sha256_file(Path(__file__).with_name("cli.py")),
        "dependency_lock": sha256_file(Path(__file__).parents[2] / "uv.lock"),
    }
    settings = {
        "engine_version": ENGINE_VERSION,
        "mode": "driving",
        "network_cost": "directed OSM edge length in meters",
        "origin_snap_limit_m": origin_snap_limit_m,
        "facility_snap_limit_m": facility_snap_limit_m,
        "network_cost_cutoff_m": network_cutoff_m,
        "opportunity_cutoffs_m": list(OPPORTUNITY_CUTOFFS_M),
        "hansen_exponential_decay_scales_m": list(HANSEN_DECAY_SCALES_M),
        "facility_opportunity_weight": "one per eligible HRSA record; not capacity",
        "population_weight": "2023 ACS 5-year B01003 estimate for each complete ZCTA",
    }
    run_hash = hashlib.sha256(
        canonical_json_bytes({"settings": settings, "inputs": input_checksums})
    ).hexdigest()[:20]
    run_id = f"lucas-engine-v{ENGINE_VERSION}-{run_hash}"

    scenarios: dict[str, Any] = {}
    all_costs, all_snap_audit = network_cost_matrix(
        graph,
        facilities,
        demands,
        origin_snap_limit_m=origin_snap_limit_m,
        facility_snap_limit_m=facility_snap_limit_m,
        network_cutoff_m=network_cutoff_m,
    )
    for scenario_id, definition in FACILITY_SCENARIOS.items():
        selected = [
            dict(facility)
            for facility in facilities
            if facility["location_type"] in definition["included_location_types"]
        ]
        selected_ids = {str(facility["facility_id"]) for facility in selected}
        costs = {
            origin_id: {
                facility_id: distance
                for facility_id, distance in destinations.items()
                if facility_id in selected_ids
            }
            for origin_id, destinations in all_costs.items()
        }
        selected_facility_snaps = {
            facility_id: details
            for facility_id, details in all_snap_audit["facility_snaps"].items()
            if facility_id in selected_ids
        }
        scenario = _summarize_scenario(
            costs,
            demands,
            selected,
            definition["label"],
            all_snap_audit["origin_snaps"],
            selected_facility_snaps,
        )
        scenario["facility_snap_audit"] = {
            facility_id: {
                "status": details["status"],
                "connector_distance_m": details["connector_distance_m"],
                "warning": details["warning"],
                "connection_validation": details["connection_validation"],
            }
            for facility_id, details in selected_facility_snaps.items()
        }
        scenarios[scenario_id] = scenario

    document: dict[str, Any] = {
        "schema_version": 1,
        "engine_version": ENGINE_VERSION,
        "run_id": run_id,
        "generated_utc": _utc_now(),
        "study_area": {
            "name": "Lucas County, Ohio",
            "county_fips": "39095",
            "zcta_count": len(demands),
            "population_estimate_sum_complete_zctas": acs_provenance["population_estimate_sum"],
            "population_description": (
                "Sum of complete-ZCTA ACS B01003 population estimates, not the population "
                "residing within Lucas County."
            ),
        },
        "provenance": {
            "input_checksums": input_checksums,
            "source_urls": {
                "hrsa": hrsa_provenance["source_url"],
                "acs": acs_provenance["source_url"],
                "osm": network_manifest["source"],
            },
            "source_vintages": {
                "hrsa": hrsa_provenance["vintage_label"],
                "acs": acs_provenance["dataset"],
                "zcta_geography": "2020 Census ZCTAs",
                "cdc_places": "Not used; existing Phase 2 results remain separate",
            },
            "licenses": {
                "osm": "Open Database License (ODbL) 1.0; © OpenStreetMap contributors",
                "accessx": "MIT; pinned reviewed upstream commit",
                "acs": "U.S. Government work; public domain in the United States",
                "hrsa": "As documented in hrsa_source_manifest.json",
                "cdc_places": "Public Domain; CDC attribution retained in Phase 2 bundle",
            },
            "network_graph": {
                "graph_version": network_manifest["graph_version"],
                "graph_id": network_manifest["graph_id"],
                "manifest_sha256": network_manifest_hash,
                "source": network_manifest["source"],
                "software": network_manifest["software"],
                "files": network_manifest["files"],
            },
            "software": {
                "python_version": platform.python_version(),
                "accessx_upstream_commit": network_manifest["software"]["accessx_upstream_commit"],
                "engine_code_sha256": input_checksums["analysis_code"],
                "advanced_methods_code_sha256": input_checksums["advanced_methods_code"],
                "network_pipeline_code_sha256": input_checksums["network_pipeline_code"],
                "scenario_definitions_code_sha256": input_checksums["scenario_definitions_code"],
                "input_validation_code_sha256": input_checksums["input_validation_code"],
                "cli_code_sha256": input_checksums["cli_code"],
                "dependency_lock_sha256": input_checksums["dependency_lock"],
            },
        },
        "method_settings": settings,
        "facility_scenarios": scenarios,
        "measure_support": supported_measures(graph),
    }
    document = _jsonable(document)
    output_root = Path(output_root)
    output_dir = output_root / run_id
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite Engine v3 run: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=False)
    result_bytes = json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
    report_bytes = _render_report(document).encode("utf-8")
    _write_once(output_dir / "advanced_results.json", result_bytes)
    _write_once(output_dir / "advanced_report.md", report_bytes)
    provenance = {
        "schema_version": 1,
        "run_id": run_id,
        "engine_version": ENGINE_VERSION,
        "generated_utc": document["generated_utc"],
        "source_checksums": input_checksums,
        "output_checksums": {
            "advanced_results.json": {
                "bytes": len(result_bytes),
                "sha256": hashlib.sha256(result_bytes).hexdigest(),
            },
            "advanced_report.md": {
                "bytes": len(report_bytes),
                "sha256": hashlib.sha256(report_bytes).hexdigest(),
            },
        },
        "preserved_inputs": {
            "engine_v2_run_id": "lucas-engine-v2.0.0-e02baa2c0932b3123236",
            "engine_v2_outputs_modified": False,
            "phase2_outputs_modified": False,
        },
    }
    provenance_bytes = json.dumps(provenance, indent=2, ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
    _write_once(output_dir / "provenance_manifest.json", provenance_bytes)
    return document, output_dir
