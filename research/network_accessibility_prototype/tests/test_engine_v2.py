from __future__ import annotations

import json
import tempfile
from pathlib import Path

import networkx as nx
import pytest
from pyproj import Transformer
from shapely.geometry import LineString

from accessbridge_network_prototype.analysis import PrototypeInputError
from accessbridge_network_prototype.engine_v2.pipeline import (
    build_edge_index,
    build_split_graph,
    engine_run_identifier,
    snap_to_edges,
    validate_study_geography,
    _run_routes,
    _weighted_summary,
    prototype_root,
)


TO_WGS84 = Transformer.from_crs("EPSG:3857", "EPSG:4326", always_xy=True)


def lon_lat(x: float, y: float) -> tuple[float, float]:
    longitude, latitude = TO_WGS84.transform(x, y)
    return latitude, longitude


def directed_graph() -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph()
    graph.graph["crs"] = "EPSG:3857"
    graph.add_node(1, x=0.0, y=0.0)
    graph.add_node(2, x=100.0, y=0.0)
    graph.add_edge(
        1,
        2,
        key=0,
        length=100.0,
        highway="residential",
        geometry=LineString([(0, 0), (100, 0)]),
        oneway=True,
    )
    return graph


def location(identifier: str, kind: str, x: float, y: float) -> dict:
    latitude, longitude = lon_lat(x, y)
    if kind == "facility":
        return {
            "facility_id": identifier,
            "location_type": "Permanent",
            "latitude": latitude,
            "longitude": longitude,
        }
    return {
        "zcta5": identifier,
        "latitude": latitude,
        "longitude": longitude,
        "population_estimate": 10,
        "population_margin_of_error": 1,
    }


def snap_set(graph, facilities, demands, origin_limit=100, facility_limit=100):
    edge_frame, edge_geometries = build_edge_index(graph)
    origin_snaps = snap_to_edges(
        demands, graph, edge_frame, edge_geometries, origin_limit
    )
    facility_snaps = snap_to_edges(
        facilities, graph, edge_frame, edge_geometries, facility_limit
    )
    return edge_frame, edge_geometries, origin_snaps, facility_snaps


def test_nearest_edge_snap_inserts_interior_position_and_preserves_directed_cost():
    graph = directed_graph()
    facilities = [location("FAC-1", "facility", 80, 0)]
    demands = [location("00001", "demand", 20, 5)]
    edge_frame, geometries, origins, facility_snaps = snap_set(
        graph, facilities, demands
    )

    assert origins[0]["connector_distance_m"] == pytest.approx(5, abs=0.01)
    assert origins[0]["edge_measure_m"] == pytest.approx(20, abs=0.01)
    assert origins[0]["status"] == "snapped"
    rows, audit, split_graph, _ = _run_routes(
        graph, facilities, demands, facility_snaps, origins, 1000
    )
    assert rows[0]["network_status"] == "reachable"
    assert rows[0]["network_path_distance_m"] == pytest.approx(60, abs=0.1)
    assert rows[0]["snap_connector_distance_m"] == pytest.approx(5, abs=0.1)
    assert audit[0]["snap_status"] == "snapped"
    assert split_graph.number_of_nodes() > graph.number_of_nodes()


def test_nearest_edge_snapping_enforces_limit_and_flags_long_connectors():
    graph = directed_graph()
    point = location("00002", "demand", 40, 8)
    frame, geometries = build_edge_index(graph)
    accepted = snap_to_edges([point], graph, frame, geometries, 10, 5)[0]
    rejected = snap_to_edges([point], graph, frame, geometries, 7, 5)[0]

    assert accepted["status"] == "snapped"
    assert accepted["warning"] == "connector_exceeds_review_threshold"
    assert rejected["status"] == "failed_snap"


def test_engine_run_identifier_is_stable_and_uses_configuration_and_input_hashes():
    settings = {"threshold_m": 1000, "directional": True}
    checksums = {"graph": "a" * 64, "demand": "b" * 64}

    run_id = engine_run_identifier(settings, checksums)
    assert run_id == engine_run_identifier(settings, dict(reversed(list(checksums.items()))))
    assert run_id != engine_run_identifier({**settings, "threshold_m": 500}, checksums)
    assert run_id != engine_run_identifier(settings, {**checksums, "graph": "c" * 64})


def test_engine_population_weighted_summary_retains_connector_measure():
    rows = [
        {
            "network_status": "reachable",
            "origin_snap_status": "snapped",
            "population_estimate": 100,
            "network_path_distance_m": 800.0,
            "network_distance_including_snap_connectors_m": 1000.0,
            "straight_line_distance_to_selected_facility_m": 500.0,
            "straight_line_distance_to_nearest_facility_m": 450.0,
        },
        {
            "network_status": "reachable",
            "origin_snap_status": "snapped",
            "population_estimate": 50,
            "network_path_distance_m": 1200.0,
            "network_distance_including_snap_connectors_m": 1400.0,
            "straight_line_distance_to_selected_facility_m": 900.0,
            "straight_line_distance_to_nearest_facility_m": 850.0,
        },
    ]

    summary = _weighted_summary(rows)
    assert summary["network_path"]["population_weighted"]["mean"] == pytest.approx(
        2800 / 3
    )
    assert summary["network_including_connectors"]["population_weighted"]["mean"] == pytest.approx(
        3400 / 3
    )
    assert summary["straight_line_same_destination"]["population_weighted"]["mean"] == pytest.approx(
        1900 / 3
    )


def test_directed_edge_does_not_route_backward_from_origin_to_facility():
    graph = directed_graph()
    facilities = [location("FAC-1", "facility", 20, 0)]
    demands = [location("00003", "demand", 80, 0)]
    _, _, origins, facility_snaps = snap_set(graph, facilities, demands)

    rows, _, _, _ = _run_routes(
        graph, facilities, demands, facility_snaps, origins, 1000
    )
    assert rows[0]["network_status"] == "unreachable_within_cost_cutoff"
    assert rows[0]["network_path_distance_m"] is None


def test_bidirectional_edge_snapping_connects_to_both_directions():
    graph = directed_graph()
    graph.add_edge(
        2,
        1,
        key=0,
        length=100.0,
        highway="residential",
        geometry=LineString([(100, 0), (0, 0)]),
        oneway=False,
    )
    facilities = [location("FAC-1", "facility", 20, 0)]
    demands = [location("00006", "demand", 80, 0)]
    _, _, origins, facility_snaps = snap_set(graph, facilities, demands)

    rows, _, _, _ = _run_routes(
        graph, facilities, demands, facility_snaps, origins, 1000
    )
    assert rows[0]["network_status"] == "reachable"
    assert rows[0]["network_path_distance_m"] == pytest.approx(60, abs=0.1)


def test_disconnected_components_are_reported_separately_from_failed_snaps():
    graph = directed_graph()
    graph.add_node(3, x=500.0, y=0.0)
    graph.add_node(4, x=600.0, y=0.0)
    graph.add_edge(
        3,
        4,
        key=0,
        length=100.0,
        highway="residential",
        geometry=LineString([(500, 0), (600, 0)]),
        oneway=True,
    )
    facilities = [location("FAC-2", "facility", 550, 0)]
    demands = [location("00004", "demand", 50, 0)]
    _, _, origins, facility_snaps = snap_set(graph, facilities, demands)

    rows, _, _, _ = _run_routes(
        graph, facilities, demands, facility_snaps, origins, 1000
    )
    assert rows[0]["origin_snap_status"] == "snapped"
    assert rows[0]["network_status"] == "unreachable_within_cost_cutoff"


def test_duplicate_facility_coordinates_preserve_identifiers_and_classification():
    graph = directed_graph()
    facilities = [
        location("FAC-B", "facility", 80, 0),
        location("FAC-A", "facility", 80, 0),
    ]
    demands = [location("00005", "demand", 20, 0)]
    _, _, origins, facility_snaps = snap_set(graph, facilities, demands)

    rows, audit, _, _ = _run_routes(
        graph, facilities, demands, facility_snaps, origins, 1000
    )
    assert len(audit) == 2
    assert {row["facility_id"] for row in audit} == {"FAC-A", "FAC-B"}
    assert rows[0]["network_nearest_facility_id"] == "FAC-A"


def test_invalid_local_geometry_is_rejected_before_geography_processing():
    invalid = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"zcta5": "00001", "county_fips": "39095"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]],
                },
            }
        ],
    }
    with tempfile.TemporaryDirectory(
        prefix=".invalid-geometry-test-", dir=prototype_root()
    ) as directory:
        path = Path(directory) / "invalid.geojson"
        path.write_text(json.dumps(invalid), encoding="utf-8")
        with pytest.raises(PrototypeInputError, match="Invalid local study geometry"):
            validate_study_geography(
                [{"zcta5": "00001"}],
                {},
                geography_dir=Path(directory),
                local_geojson=path,
            )
