from __future__ import annotations

import math

import networkx as nx
import pytest
from pyproj import Transformer
from shapely.geometry import LineString

from accessbridge_network_prototype.advanced_accessibility import (
    cumulative_opportunities,
    enhanced_two_step_fca,
    hansen_accessibility,
    network_cost_matrix,
    population_weighted_mean,
    summarize_network_opportunities,
    two_step_fca,
)
from accessbridge_network_prototype.analysis import PrototypeInputError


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


def test_cumulative_opportunities_and_hansen_use_network_distance():
    costs = {
        "00001": {"FAC-A": 1000.0, "FAC-B": 5000.0, "FAC-C": None},
        "00002": {"FAC-A": 2500.0, "FAC-B": 8000.0, "FAC-C": None},
    }
    supply = {"FAC-A": 1.0, "FAC-B": 1.0, "FAC-C": 1.0}

    opportunities = cumulative_opportunities(costs, supply, [2500, 5000])
    assert opportunities == {
        "00001": {"2500": 1.0, "5000": 2.0},
        "00002": {"2500": 1.0, "5000": 1.0},
    }
    expected = pytest.approx(math.exp(-0.2) + math.exp(-1))
    assert hansen_accessibility({"00001": costs["00001"]}, supply, 5000)["00001"] == expected


def test_2sfca_and_e2sfca_match_hand_calculated_values():
    costs = {
        "00001": {"FAC-A": 1000.0, "FAC-B": 5000.0},
        "00002": {"FAC-A": 3000.0, "FAC-B": None},
    }
    demand = {"00001": 100.0, "00002": 100.0}
    capacity = {"FAC-A": 20.0, "FAC-B": 10.0}

    assert two_step_fca(costs, demand, capacity, 3000) == {
        "00001": pytest.approx(0.1),
        "00002": pytest.approx(0.1),
    }
    enhanced = enhanced_two_step_fca(costs, demand, capacity, [2000, 5000], [1, 0.5])
    assert enhanced["00001"] == pytest.approx(7 / 30)
    assert enhanced["00002"] == pytest.approx(2 / 30)


def test_fca_rejects_missing_or_invalid_capacity_inputs():
    costs = {"00001": {"FAC-A": 1000.0}}
    with pytest.raises(PrototypeInputError, match="capacity"):
        two_step_fca(costs, {"00001": 100.0}, {}, 2000)
    with pytest.raises(PrototypeInputError, match="[Cc]apacity"):
        enhanced_two_step_fca(costs, {"00001": 100.0}, {"FAC-A": -1}, [2000], [1])


def test_population_weighted_summary_excludes_missing_values_explicitly():
    assert population_weighted_mean(
        {"00001": 10.0, "00002": None}, {"00001": 100.0, "00002": 50.0}
    ) == pytest.approx(10)
    with pytest.raises(PrototypeInputError, match="same origins"):
        population_weighted_mean({"00001": 1.0}, {"00002": 1.0})


def test_opportunity_summary_reports_population_gaps_without_underserved_claim():
    costs = {
        "00001": {"FAC-A": 1000.0},
        "00002": {"FAC-A": None},
    }
    summary = summarize_network_opportunities(
        costs,
        {"00001": 100.0, "00002": 50.0},
        {"FAC-A": "Permanent"},
        cutoffs_m=[2500],
        decay_scales_m=[5000],
    )

    assert summary["summary"]["population_weighted_facility_opportunities_within_m"]["2500"] == pytest.approx(
        2 / 3
    )
    gap = summary["summary"]["population_with_zero_facility_opportunities_within_m"]["2500"]
    assert gap["population_estimate"] == 50
    assert "not a validated underserved-area classification" in gap["interpretation"]


def test_network_cost_matrix_preserves_direction_and_snap_diagnostics():
    graph = directed_graph()
    facilities = [location("FAC-1", "facility", 20, 0)]
    demands = [
        location("00001", "demand", 80, 0),
        location("00002", "demand", 20, 0),
        location("00003", "demand", 500, 0),
    ]

    costs, audit = network_cost_matrix(
        graph,
        facilities,
        demands,
        origin_snap_limit_m=25,
        facility_snap_limit_m=25,
        network_cutoff_m=1000,
    )

    assert costs["00001"]["FAC-1"] is None
    assert costs["00002"]["FAC-1"] == pytest.approx(0)
    assert costs["00003"]["FAC-1"] is None
    assert audit["origin_snaps"]["00003"]["status"] == "failed_snap"
