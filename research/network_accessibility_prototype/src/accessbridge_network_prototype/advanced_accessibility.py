from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import networkx as nx

from accessbridge_network_prototype.analysis import PrototypeInputError
from accessbridge_network_prototype.engine_v2.pipeline import (
    build_edge_index,
    build_split_graph,
    snap_to_edges,
)


OPPORTUNITY_CUTOFFS_M = (2500, 5000, 10000)
HANSEN_DECAY_SCALES_M = (2500, 5000, 10000)
DEFAULT_NETWORK_CUTOFF_M = 100_000.0
ENGINE_VERSION = "3.0.0"


def _validate_unique(rows: Sequence[Mapping[str, Any]], field: str, label: str) -> None:
    identifiers = [str(row.get(field, "")) for row in rows]
    if any(not identifier for identifier in identifiers) or len(identifiers) != len(set(identifiers)):
        raise PrototypeInputError(f"{label} identifiers must be present and unique")


def _validate_costs(costs: Mapping[str, Mapping[str, float | None]]) -> None:
    for origin_id, destinations in costs.items():
        if not isinstance(origin_id, str) or not origin_id:
            raise PrototypeInputError("Cost matrix origin IDs must be non-empty strings")
        for destination_id, cost in destinations.items():
            if not isinstance(destination_id, str) or not destination_id:
                raise PrototypeInputError("Cost matrix destination IDs must be non-empty strings")
            if cost is not None and (
                not isinstance(cost, (int, float)) or not math.isfinite(cost) or cost < 0
            ):
                raise PrototypeInputError(
                    f"Cost from {origin_id} to {destination_id} must be finite and non-negative"
                )


def cumulative_opportunities(
    costs: Mapping[str, Mapping[str, float | None]],
    supply: Mapping[str, float],
    cutoffs: Sequence[float],
) -> dict[str, dict[str, float]]:
    """Count/sum reachable facility opportunities within directed-network cost cutoffs."""
    _validate_costs(costs)
    if not cutoffs or any(not math.isfinite(cutoff) or cutoff <= 0 for cutoff in cutoffs):
        raise ValueError("Opportunity cutoffs must be positive finite values")
    if len(set(cutoffs)) != len(cutoffs):
        raise ValueError("Opportunity cutoffs must be unique")
    if set(destination for row in costs.values() for destination in row) - set(supply):
        raise PrototypeInputError("Every destination in the cost matrix needs a supply value")
    if any(not math.isfinite(value) or value < 0 for value in supply.values()):
        raise PrototypeInputError("Opportunity supply must be finite and non-negative")

    result: dict[str, dict[str, float]] = {}
    for origin_id, destination_costs in costs.items():
        result[origin_id] = {}
        for cutoff in sorted(cutoffs):
            result[origin_id][str(int(cutoff))] = sum(
                supply[destination_id]
                for destination_id, distance in destination_costs.items()
                if distance is not None and distance <= cutoff
            )
    return result


def hansen_accessibility(
    costs: Mapping[str, Mapping[str, float | None]],
    opportunity_supply: Mapping[str, float],
    decay_scale_m: float,
) -> dict[str, float]:
    """Compute a Hansen-style potential-access sum with exponential distance decay.

    A_i = sum_j S_j * exp(-c_ij / scale). The scale is a sensitivity parameter,
    not an empirically estimated or validated healthcare travel threshold.
    """
    _validate_costs(costs)
    if not math.isfinite(decay_scale_m) or decay_scale_m <= 0:
        raise ValueError("Hansen decay scale must be positive and finite")
    if set(destination for row in costs.values() for destination in row) - set(opportunity_supply):
        raise PrototypeInputError("Every destination in the cost matrix needs a supply value")
    if any(not math.isfinite(value) or value < 0 for value in opportunity_supply.values()):
        raise PrototypeInputError("Hansen opportunity supply must be finite and non-negative")
    return {
        origin_id: sum(
            opportunity_supply[destination_id] * math.exp(-distance / decay_scale_m)
            for destination_id, distance in destination_costs.items()
            if distance is not None
        )
        for origin_id, destination_costs in costs.items()
    }


def two_step_fca(
    costs: Mapping[str, Mapping[str, float | None]],
    demand: Mapping[str, float],
    facility_capacity: Mapping[str, float],
    catchment_m: float,
) -> dict[str, float]:
    """Calculate standard 2SFCA using supplied, validated capacity and demand inputs."""
    _validate_costs(costs)
    _validate_fca_inputs(costs, demand, facility_capacity, catchment_m)
    facility_ratios: dict[str, float] = {}
    for facility_id, capacity in facility_capacity.items():
        catchment_demand = sum(
            demand[origin_id]
            for origin_id, destinations in costs.items()
            if destinations.get(facility_id) is not None
            and destinations[facility_id] <= catchment_m
        )
        facility_ratios[facility_id] = capacity / catchment_demand if catchment_demand else 0.0
    return {
        origin_id: sum(
            facility_ratios[facility_id]
            for facility_id, distance in destinations.items()
            if distance is not None and distance <= catchment_m
        )
        for origin_id, destinations in costs.items()
    }


def enhanced_two_step_fca(
    costs: Mapping[str, Mapping[str, float | None]],
    demand: Mapping[str, float],
    facility_capacity: Mapping[str, float],
    distance_bands_m: Sequence[float],
    distance_weights: Sequence[float],
) -> dict[str, float]:
    """Calculate E2SFCA with caller-supplied nested bands and non-increasing weights."""
    _validate_costs(costs)
    if not distance_bands_m or len(distance_bands_m) != len(distance_weights):
        raise ValueError("E2SFCA requires equally sized, non-empty distance bands and weights")
    if any(not math.isfinite(value) or value <= 0 for value in distance_bands_m):
        raise ValueError("E2SFCA distance bands must be positive and finite")
    if any(left >= right for left, right in zip(distance_bands_m, distance_bands_m[1:])):
        raise ValueError("E2SFCA distance bands must be strictly increasing")
    if any(not math.isfinite(value) or value < 0 for value in distance_weights):
        raise ValueError("E2SFCA weights must be finite and non-negative")
    if any(left < right for left, right in zip(distance_weights, distance_weights[1:])):
        raise ValueError("E2SFCA weights must be non-increasing with distance")
    _validate_fca_inputs(costs, demand, facility_capacity, distance_bands_m[-1])

    facility_ratios: dict[str, float] = {}
    for facility_id, capacity in facility_capacity.items():
        weighted_demand = 0.0
        for origin_id, destinations in costs.items():
            distance = destinations.get(facility_id)
            weight = _band_weight(distance, distance_bands_m, distance_weights)
            weighted_demand += demand[origin_id] * weight
        facility_ratios[facility_id] = (
            capacity / weighted_demand if weighted_demand else 0.0
        )
    return {
        origin_id: sum(
            facility_ratios[facility_id]
            * _band_weight(distance, distance_bands_m, distance_weights)
            for facility_id, distance in destinations.items()
        )
        for origin_id, destinations in costs.items()
    }


def _band_weight(
    distance: float | None,
    distance_bands_m: Sequence[float],
    distance_weights: Sequence[float],
) -> float:
    if distance is None:
        return 0.0
    for cutoff, weight in zip(distance_bands_m, distance_weights):
        if distance <= cutoff:
            return weight
    return 0.0


def _validate_fca_inputs(
    costs: Mapping[str, Mapping[str, float | None]],
    demand: Mapping[str, float],
    capacity: Mapping[str, float],
    maximum_distance_m: float,
) -> None:
    if not math.isfinite(maximum_distance_m) or maximum_distance_m <= 0:
        raise ValueError("FCA catchment distance must be positive and finite")
    if set(costs) != set(demand):
        raise PrototypeInputError("Each cost-matrix origin needs one demand value and vice versa")
    destinations = set(destination_id for row in costs.values() for destination_id in row)
    if destinations != set(capacity):
        raise PrototypeInputError("Each cost-matrix destination needs one capacity value and vice versa")
    for label, inputs in (("demand", demand), ("facility capacity", capacity)):
        if any(not math.isfinite(value) or value < 0 for value in inputs.values()):
            raise PrototypeInputError(f"{label.title()} values must be finite and non-negative")


def population_weighted_mean(
    values: Mapping[str, float | None], population: Mapping[str, float]
) -> float | None:
    if set(values) != set(population):
        raise PrototypeInputError("Accessibility values and population weights must cover the same origins")
    denominator = sum(
        weight for origin_id, weight in population.items() if values[origin_id] is not None
    )
    if denominator <= 0:
        return None
    return sum(
        float(values[origin_id]) * weight
        for origin_id, weight in population.items()
        if values[origin_id] is not None
    ) / denominator


def network_cost_matrix(
    graph: nx.MultiDiGraph,
    facilities: Sequence[Mapping[str, Any]],
    demands: Sequence[Mapping[str, Any]],
    origin_snap_limit_m: float = 1000,
    facility_snap_limit_m: float = 500,
    network_cutoff_m: float = DEFAULT_NETWORK_CUTOFF_M,
) -> tuple[dict[str, dict[str, float | None]], dict[str, Any]]:
    """Compute directed edge-length costs for every snapped origin/facility pair."""
    if not facilities or not demands:
        raise PrototypeInputError("Network cost matrix requires facilities and demand locations")
    _validate_unique(facilities, "facility_id", "Facility")
    _validate_unique(demands, "zcta5", "Demand")
    if not math.isfinite(network_cutoff_m) or network_cutoff_m <= 0:
        raise ValueError("Network cutoff must be positive and finite")

    edge_frame, geometry_by_edge = build_edge_index(graph)
    origin_snaps = snap_to_edges(demands, graph, edge_frame, geometry_by_edge, origin_snap_limit_m)
    facility_snaps = snap_to_edges(facilities, graph, edge_frame, geometry_by_edge, facility_snap_limit_m)
    combined_snaps = [
        {**snap, "location_id": str(demand["zcta5"])}
        for demand, snap in zip(demands, origin_snaps)
    ] + [
        {**snap, "location_id": str(facility["facility_id"])}
        for facility, snap in zip(facilities, facility_snaps)
    ]
    split_graph, snap_nodes = build_split_graph(graph, combined_snaps, geometry_by_edge)
    facility_audit = {
        str(facility["facility_id"]): snap
        for facility, snap in zip(facilities, facility_snaps)
    }
    results: dict[str, dict[str, float | None]] = {}
    for demand, origin_snap in zip(demands, origin_snaps):
        origin_id = str(demand["zcta5"])
        if origin_snap["status"] != "snapped":
            results[origin_id] = {
                str(facility["facility_id"]): None for facility in facilities
            }
            continue
        source_node = snap_nodes[origin_id]
        distances = nx.single_source_dijkstra_path_length(
            split_graph,
            source_node,
            cutoff=network_cutoff_m,
            weight="length",
        )
        row: dict[str, float | None] = {}
        for facility in facilities:
            facility_id = str(facility["facility_id"])
            facility_snap = facility_audit[facility_id]
            facility_node = snap_nodes.get(facility_id)
            row[facility_id] = (
                float(distances[facility_node])
                if facility_snap["status"] == "snapped"
                and facility_node in distances
                else None
            )
        results[origin_id] = row
    return results, {
        "origin_snaps": {
            str(demand["zcta5"]): snap for demand, snap in zip(demands, origin_snaps)
        },
        "facility_snaps": facility_audit,
        "graph_node_count": split_graph.number_of_nodes(),
        "graph_directed_edge_count": split_graph.number_of_edges(),
    }


def summarize_network_opportunities(
    costs: Mapping[str, Mapping[str, float | None]],
    population: Mapping[str, float],
    facility_types: Mapping[str, str],
    cutoffs_m: Sequence[int] = OPPORTUNITY_CUTOFFS_M,
    decay_scales_m: Sequence[int] = HANSEN_DECAY_SCALES_M,
) -> dict[str, Any]:
    if set(population) != set(costs):
        raise PrototypeInputError("Population estimates must match every cost-matrix origin")
    if any(not math.isfinite(value) or value < 0 for value in population.values()):
        raise PrototypeInputError("Population estimates must be finite and non-negative")
    destination_ids = set(destination for row in costs.values() for destination in row)
    if destination_ids != set(facility_types):
        raise PrototypeInputError("Facility classifications must cover every destination")

    counts = cumulative_opportunities(
        costs,
        {destination_id: 1.0 for destination_id in destination_ids},
        cutoffs_m,
    )
    by_origin: dict[str, dict[str, Any]] = {}
    for origin_id in costs:
        by_origin[origin_id] = {
            "cumulative_facility_opportunities_within_m": {
                cutoff: int(count) for cutoff, count in counts[origin_id].items()
            },
            "cumulative_facility_opportunities_by_class_within_m": {
                str(cutoff): {
                    facility_class: sum(
                        1
                        for facility_id, distance in costs[origin_id].items()
                        if facility_types[facility_id] == facility_class
                        and distance is not None
                        and distance <= cutoff
                    )
                    for facility_class in sorted(set(facility_types.values()))
                }
                for cutoff in cutoffs_m
            },
            "hansen_count_potential_by_decay_scale_m": {
                str(scale): hansen_accessibility(
                    {origin_id: costs[origin_id]},
                    {facility_id: 1.0 for facility_id in destination_ids},
                    scale,
                )[origin_id]
                for scale in decay_scales_m
            },
            "population_estimate_complete_zcta": population[origin_id],
            "network_status": (
                "reachable_to_at_least_one_facility"
                if any(distance is not None for distance in costs[origin_id].values())
                else "no_facility_route_within_cutoff_or_failed_snap"
            ),
        }

    total_population = sum(population.values())
    summary: dict[str, Any] = {
        "origin_count": len(costs),
        "population_estimate_sum_complete_zctas": total_population,
        "population_is_complete_zcta_acs_total_not_county_population": True,
        "cumulative_opportunity_cutoffs_m": list(cutoffs_m),
        "hansen_exponential_decay_scales_m": list(decay_scales_m),
        "population_weighted_hansen_count_potential": {},
        "population_weighted_facility_opportunities_within_m": {},
        "population_with_zero_facility_opportunities_within_m": {},
    }
    for scale in decay_scales_m:
        value_map = {
            origin_id: row["hansen_count_potential_by_decay_scale_m"][str(scale)]
            for origin_id, row in by_origin.items()
        }
        summary["population_weighted_hansen_count_potential"][str(scale)] = (
            population_weighted_mean(value_map, population)
        )
    for cutoff in cutoffs_m:
        value_map = {
            origin_id: float(row["cumulative_facility_opportunities_within_m"][str(cutoff)])
            for origin_id, row in by_origin.items()
        }
        zero_population = sum(
            population[origin_id]
            for origin_id, value in value_map.items()
            if value == 0
        )
        summary["population_weighted_facility_opportunities_within_m"][str(cutoff)] = (
            population_weighted_mean(value_map, population)
        )
        summary["population_with_zero_facility_opportunities_within_m"][str(cutoff)] = {
            "population_estimate": zero_population,
            "population_pct": (
                100 * zero_population / total_population if total_population > 0 else None
            ),
            "zcta_count": sum(value == 0 for value in value_map.values()),
            "interpretation": (
                "Distance-based opportunity gap under this exploratory network cutoff; "
                "not a validated underserved-area classification."
            ),
        }
    return {"summary": summary, "origin_results": by_origin}


def supported_measures(graph: nx.MultiDiGraph) -> dict[str, Any]:
    edges = list(graph.edges(data=True))
    attrs = {key for _, _, data in edges for key in data}
    return {
        "network_distance": {
            "status": "supported",
            "modes": ["driving"],
            "graph_id_required": "archived Lucas County directed OSM drive graph",
            "cost_attribute": "OSM edge length in meters",
        },
        "walking_network": {
            "status": "unsupported",
            "reason": "No walking-specific graph is archived; the motor-vehicle graph omits pedestrian paths.",
        },
        "cycling_network": {
            "status": "unsupported",
            "reason": "No cycling-specific graph is archived; the motor-vehicle graph does not encode bicycle access rules.",
        },
        "travel_time": {
            "status": "unsupported",
            "reason": (
                "The archived graph contains only partial maxspeed tags and no validated edge travel-time profile; "
                "posted limits are not treated as actual travel speeds."
            ),
            "maxspeed_tagged_edge_count": sum(data.get("maxspeed") is not None for _, _, data in edges),
            "directed_edge_count": len(edges),
            "travel_time_edge_count": sum("travel_time" in data for _, _, data in edges),
        },
        "facility_capacity_adjusted_models": {
            "status": "unsupported_for_lucas_run",
            "reason": (
                "HRSA service-site records have no validated service-specific capacity field. "
                "A site count is not capacity; generic 2SFCA/E2SFCA kernels require explicit capacity inputs."
            ),
            "available_facility_record_count": "facility records only; capacity unavailable",
        },
        "service_specific_population_demand": {
            "status": "unsupported_for_lucas_run",
            "reason": (
                "The validated demand input is complete-ZCTA total population (ACS B01003), "
                "not service-specific demand or population allocated to within-ZCTA locations."
            ),
        },
        "cumulative_opportunities": {
            "status": "supported",
            "supply_definition": "One opportunity per active HRSA FQHC Service Site record; not provider capacity.",
        },
        "hansen_potential_access": {
            "status": "supported_as_count_based_geographic_potential",
            "supply_definition": "One opportunity per active HRSA FQHC Service Site record; not provider capacity.",
            "decay_function": "exp(-network_path_distance_m / decay_scale_m)",
        },
        "network_distance_isochrones": {
            "status": "supported_as_distance_catchments",
            "reason": "Can be generated from directed graph lengths and explicit distance cutoffs; not travel-time isochrones.",
        },
        "cdc_places_as_demand": {
            "status": "not_used",
            "reason": (
                "CDC PLACES supplies modeled area-level prevalence estimates, not population counts or patient demand; "
                "existing Phase 2 values are preserved as separate context."
            ),
        },
        "osm_live_requests_during_analysis": False,
        "graph_edge_attributes": sorted(attrs),
    }
