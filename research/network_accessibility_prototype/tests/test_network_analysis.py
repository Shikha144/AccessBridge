from __future__ import annotations

import json

import networkx as nx
import pytest
from pyproj import Transformer

from accessbridge_network_prototype.analysis import (
    analyze_locations,
    canonical_json_bytes,
    make_run_document,
)


TO_WGS84 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)


def lon_lat(x: float, y: float) -> tuple[float, float]:
    longitude, latitude = TO_WGS84.transform(x, y)
    return latitude, longitude


def synthetic_graph() -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph()
    graph.graph["crs"] = "EPSG:3857"
    for node_id, (x, y) in {
        1: (0, 0),
        2: (100, 0),
        3: (100, 100),
        4: (200, 100),
        5: (1000, 1000),
    }.items():
        graph.add_node(node_id, x=x, y=y)
    graph.add_edge(1, 2, length=100.0)
    graph.add_edge(2, 3, length=100.0)
    graph.add_edge(3, 4, length=100.0)
    return graph


def test_accessx_network_distances_snapping_and_unreachable_origins():
    graph = synthetic_graph()
    origin_a_lat, origin_a_lon = lon_lat(0, 0)
    origin_b_lat, origin_b_lon = lon_lat(1000, 1000)
    origin_c_lat, origin_c_lon = lon_lat(10_000, 0)
    facility_lat, facility_lon = lon_lat(200, 100)
    failed_facility_lat, failed_facility_lon = lon_lat(50_000, 50_000)

    facilities = [
        {
            "facility_id": "FAC-REACHABLE",
            "location_type": "Permanent",
            "latitude": facility_lat,
            "longitude": facility_lon,
        },
        {
            "facility_id": "FAC-FAILED-SNAP",
            "location_type": "Mobile",
            "latitude": failed_facility_lat,
            "longitude": failed_facility_lon,
        },
    ]
    demands = [
        {
            "zcta5": "00001",
            "latitude": origin_a_lat,
            "longitude": origin_a_lon,
            "population_estimate": 100,
            "population_margin_of_error": 10,
        },
        {
            "zcta5": "00002",
            "latitude": origin_b_lat,
            "longitude": origin_b_lon,
            "population_estimate": 50,
            "population_margin_of_error": 8,
        },
        {
            "zcta5": "00003",
            "latitude": origin_c_lat,
            "longitude": origin_c_lon,
            "population_estimate": 25,
            "population_margin_of_error": 6,
        },
    ]

    result = analyze_locations(
        graph,
        facilities,
        demands,
        {
            "origin_snap_distance_limit_m": 500,
            "facility_snap_distance_limit_m": 500,
            "network_cost_cutoff_m": 1000,
        },
    )
    by_zcta = {row["zcta5"]: row for row in result["origin_results"]}

    reachable = by_zcta["00001"]
    assert reachable["network_status"] == "reachable"
    assert reachable["network_nearest_facility_id"] == "FAC-REACHABLE"
    assert reachable["network_path_distance_m"] == pytest.approx(300)
    assert reachable["snap_connector_distance_m"] == pytest.approx(0)
    assert reachable["network_distance_including_snap_connectors_m"] == pytest.approx(300)
    assert reachable["straight_line_distance_to_same_facility_m"] == pytest.approx(
        223.356895, abs=0.001
    )

    assert by_zcta["00002"]["network_status"] == "unreachable_within_cost_cutoff"
    assert by_zcta["00003"]["network_status"] == "origin_snap_failed"
    assert result["summary"]["facility_snap_failed_count"] == 1
    assert result["summary"]["origin_snap_failed_count"] == 1
    assert result["summary"]["unreachable_within_cost_cutoff_count"] == 1
    assert result["summary"]["reachable_population_estimate"] == 100
    assert result["summary"]["population_reachability_pct"] == pytest.approx(100 / 175 * 100)
    assert result["summary"]["population_weighted_network_path_distance_m"] == pytest.approx(
        300
    )
    assert result["summary"]["population_weighted_network_to_straight_line_ratio"] == pytest.approx(
        300 / reachable["straight_line_distance_to_same_facility_m"]
    )


def test_directed_graph_does_not_route_against_one_way_edges():
    graph = synthetic_graph()
    origin_lat, origin_lon = lon_lat(200, 100)
    facility_lat, facility_lon = lon_lat(0, 0)
    result = analyze_locations(
        graph,
        [
            {
                "facility_id": "FAC-1",
                "location_type": "Permanent",
                "latitude": facility_lat,
                "longitude": facility_lon,
            }
        ],
        [
            {
                "zcta5": "00004",
                "latitude": origin_lat,
                "longitude": origin_lon,
                "population_estimate": 1,
                "population_margin_of_error": 0,
            }
        ],
        {
            "origin_snap_distance_limit_m": 500,
            "facility_snap_distance_limit_m": 500,
            "network_cost_cutoff_m": 1000,
        },
    )

    assert result["origin_results"][0]["network_status"] == "unreachable_within_cost_cutoff"


def test_machine_readable_provenance_serializes_and_run_id_is_stable():
    graph = synthetic_graph()
    origin_lat, origin_lon = lon_lat(0, 0)
    facility_lat, facility_lon = lon_lat(200, 100)
    analysis = analyze_locations(
        graph,
        [
            {
                "facility_id": "FAC-1",
                "location_type": "Permanent",
                "latitude": facility_lat,
                "longitude": facility_lon,
            }
        ],
        [
            {
                "zcta5": "00001",
                "latitude": origin_lat,
                "longitude": origin_lon,
                "population_estimate": 100,
                "population_margin_of_error": 10,
            }
        ],
    )
    hrsa = {"sha256": "a" * 64}
    acs = {"sha256": "b" * 64, "demand_locations_sha256": "c" * 64}
    graph_manifest = {
        "graph_version": "synthetic",
        "graph_id": "d" * 64,
        "source": {"dataset": "synthetic"},
        "software": {"accessx_upstream_commit": "pinned"},
        "files": {},
    }

    first = make_run_document(
        analysis, hrsa, acs, graph_manifest, "e" * 64, generated_utc="2026-01-01T00:00:00Z"
    )
    second = make_run_document(
        analysis, hrsa, acs, graph_manifest, "e" * 64, generated_utc="2026-01-02T00:00:00Z"
    )
    assert first["run_id"] == second["run_id"]
    serialized = canonical_json_bytes(first)
    restored = json.loads(serialized)
    assert restored["source_provenance"]["network_graph"]["graph_id"] == "d" * 64
    assert restored["methodology"]["two_step_floating_catchment_area"].startswith("Not calculated")
