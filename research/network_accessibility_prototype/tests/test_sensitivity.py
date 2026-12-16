from __future__ import annotations

import csv
import json
import tempfile
from pathlib import Path

import networkx as nx
import pytest

from accessbridge_network_prototype.analysis import analyze_locations, sha256_file
from accessbridge_network_prototype.sensitivity import (
    BASELINE_SNAP_SETTINGS,
    FACILITY_SCENARIOS,
    _subset_facilities,
    run_sensitivity_analysis,
    scenario_run_id,
    summarize_distribution,
    weighted_quantile,
)
from test_network_analysis import lon_lat


def _synthetic_inputs():
    graph = nx.MultiDiGraph()
    graph.graph["crs"] = "EPSG:3857"
    for node_id, (x, y) in {
        1: (0, 0),
        2: (100, 0),
        3: (200, 0),
        4: (300, 0),
        5: (1000, 1000),
    }.items():
        graph.add_node(node_id, x=x, y=y)
    graph.add_edge(1, 2, length=100.0)
    graph.add_edge(2, 3, length=100.0)
    graph.add_edge(3, 4, length=100.0)

    def facility(facility_id, location_type, x, y):
        latitude, longitude = lon_lat(x, y)
        return {
            "facility_id": facility_id,
            "location_type": location_type,
            "latitude": latitude,
            "longitude": longitude,
        }

    def demand(zcta5, x, y, population):
        latitude, longitude = lon_lat(x, y)
        return {
            "zcta5": zcta5,
            "latitude": latitude,
            "longitude": longitude,
            "population_estimate": population,
            "population_margin_of_error": 0,
        }

    facilities = [
        facility("PERM-1", "Permanent", 300, 0),
        facility("SEASON-1", "Seasonal", 300, 0),
        facility("MOBILE-1", "Mobile", 0, 400),
    ]
    demands = [
        demand("00001", 0, 400, 100),
        demand("00002", 1000, 1000, 50),
    ]
    return graph, facilities, demands


def test_facility_scenarios_filter_classes_without_coordinate_deduplication():
    _, facilities, _ = _synthetic_inputs()
    all_classes = _subset_facilities(
        facilities, FACILITY_SCENARIOS["all_classes"]["included_location_types"]
    )
    permanent_seasonal = _subset_facilities(
        facilities, FACILITY_SCENARIOS["without_mobile"]["included_location_types"]
    )
    permanent_only = _subset_facilities(
        facilities, FACILITY_SCENARIOS["permanent_only"]["included_location_types"]
    )

    assert [row["facility_id"] for row in all_classes] == [
        "PERM-1",
        "SEASON-1",
        "MOBILE-1",
    ]
    assert len({(row["latitude"], row["longitude"]) for row in all_classes}) == 2
    assert [row["facility_id"] for row in permanent_seasonal] == ["PERM-1", "SEASON-1"]
    assert [row["facility_id"] for row in permanent_only] == ["PERM-1"]


def test_weighted_mean_and_inverse_ecdf_percentiles_are_hand_checkable():
    values = [10.0, 20.0, 30.0]
    weights = [1, 3, 6]

    assert weighted_quantile(values, weights, 0) == 10
    assert weighted_quantile(values, weights, 0.25) == 20
    assert weighted_quantile(values, weights, 0.5) == 30
    assert weighted_quantile(values, weights, 0.75) == 30
    result = summarize_distribution(values, weights)
    assert result["population_weighted"]["mean"] == pytest.approx(25)
    assert result["unweighted"]["mean"] == pytest.approx(20)
    assert result["population_weighted"]["median"] == 30
    with pytest.raises(ValueError, match="non-negative"):
        weighted_quantile(values, [1, -1, 1], 0.5)


def test_scenario_run_ids_are_deterministic_and_sensitive_to_settings():
    args = (
        "snap_threshold",
        "origin_500m",
        {"origin_snap_distance_limit_m": 500},
        {"graph": "a" * 64},
        "code",
        "lock",
    )
    assert scenario_run_id(*args) == scenario_run_id(*args)
    assert scenario_run_id(*args) != scenario_run_id(
        args[0], args[1], {"origin_snap_distance_limit_m": 1000}, *args[3:]
    )


def test_sensitivity_outputs_provenance_and_preserve_baseline_artifacts():
    graph, facilities, demands = _synthetic_inputs()
    baseline_analysis = analyze_locations(
        graph, facilities, demands, BASELINE_SNAP_SETTINGS
    )
    hrsa = {
        "classification": {
            "site_status": "Active",
            "health_center_type": "FQHC",
            "health_center_type_description": "Service Site",
            "county_fips": "39095",
        }
    }
    acs = {"population_estimate_sum": 150}
    network_manifest = {
        "graph_version": "synthetic-v1",
        "graph_id": "g" * 64,
        "source": {"dataset": "synthetic"},
        "software": {"accessx_upstream_commit": "pinned"},
        "files": {"graph.gpkg": {"bytes": 1, "sha256": "f" * 64}},
    }

    with tempfile.TemporaryDirectory(prefix="sensitivity-test-") as directory:
        root = Path(directory)
        baseline_results = root / "baseline.json"
        baseline_report = root / "baseline.md"
        baseline_results.write_text(
            json.dumps({"summary": baseline_analysis["summary"]}), encoding="utf-8"
        )
        baseline_report.write_text("unchanged baseline\n", encoding="utf-8")
        original_hashes = {
            baseline_results: sha256_file(baseline_results),
            baseline_report: sha256_file(baseline_report),
        }
        inputs = {
            "original_baseline_results": original_hashes[baseline_results],
            "original_baseline_report": original_hashes[baseline_report],
            "network_graph": "f" * 64,
        }
        document, output_dir = run_sensitivity_analysis(
            graph=graph,
            facilities=facilities,
            demand_locations=demands,
            hrsa_provenance=hrsa,
            acs_provenance=acs,
            network_manifest=network_manifest,
            network_manifest_sha256="e" * 64,
            input_checksums=inputs,
            output_dir=root / "outputs",
            preserved_baseline_paths={
                "baseline_results": baseline_results,
                "baseline_report": baseline_report,
            },
            baseline_reference_document={"summary": baseline_analysis["summary"]},
            generated_utc="2026-01-01T00:00:00Z",
        )

        assert document["analysis_run_id"].startswith("lucas-sensitivity-")
        assert document["facility_scenarios"]["all_classes"]["eligible_facility_count"] == 3
        assert document["facility_scenarios"]["without_mobile"]["eligible_facility_count"] == 2
        assert document["facility_scenarios"]["permanent_only"]["eligible_facility_count"] == 1
        assert document["snapping_scenarios"]["origin_250m_facility_fixed_500m"][
            "summary"
        ]["origin_snap_failed_count"] == 1
        assert document["snapping_scenarios"]["origin_500m_facility_fixed_500m"][
            "summary"
        ]["origin_snap_failed_count"] == 0
        assert document["snapping_scenarios"]["origin_500m_facility_fixed_500m"][
            "summary"
        ]["unreachable_within_cost_cutoff_count"] == 1
        assert document["snapping_scenarios"]["facility_250m_origin_fixed_1000m"][
            "summary"
        ]["facility_snap_failed_count"] == 1

        expected_files = {
            "facility_scenario_comparison.csv",
            "snapping_threshold_comparison.csv",
            "zcta_scenario_comparison.csv",
            "facility_scenario_distances.png",
            "snap_threshold_sensitivity.png",
            "zcta_distance_scatter.png",
            "scenario_results.json",
            "sensitivity_report.md",
            "provenance_manifest.json",
        }
        assert expected_files == {path.name for path in output_dir.iterdir()}
        manifest = json.loads(
            (output_dir / "provenance_manifest.json").read_text(encoding="utf-8")
        )
        assert manifest["input_checksums"] == inputs
        for filename, details in manifest["outputs"].items():
            path = output_dir / filename
            assert path.stat().st_size == details["bytes"]
            assert sha256_file(path) == details["sha256"]
        with (output_dir / "zcta_scenario_comparison.csv").open(
            encoding="utf-8", newline=""
        ) as file:
            zcta_rows = list(csv.DictReader(file))
        assert len(zcta_rows) == len(demands) * 3
        assert {path: sha256_file(path) for path in original_hashes} == original_hashes
