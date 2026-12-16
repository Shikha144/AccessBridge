from __future__ import annotations

import csv
import hashlib
import json
import math
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import geopandas as gpd
import osmnx as ox
from accessx import build_network, compute_nearest_poi_cost, load_graph, save_graph
from pyproj import CRS
from shapely.geometry import Point


COUNTY_FIPS = "39095"
FQHC_TYPE = "Federally Qualified Health Center (FQHC)"
SITE_CLASSIFICATION = "Service Site"
FACILITY_CATEGORY = "fqhc_service_site"
ACCESSX_COMMIT = "c971f081bef01d7e0d329860df6c0fd5bb1bdfc7"
PROTOTYPE_VERSION = "0.1.0"
NETWORK_BASENAME = "lucas_county_drive"
NETWORK_BUILD_SETTINGS = {
    "buffer_m": 3000,
    "network_type": "drive",
    "simplify": True,
    "retain_all": True,
    "remove_isolates": True,
    "undirected": False,
    "city_epsg": 26917,
}
EARTH_RADIUS_M = 6_371_008.8
REQUIRED_HRSA_COLUMNS = {
    "BPHC Assigned Number",
    "Site Name",
    "Site State Abbreviation",
    "Site Status Description",
    "Health Center Type",
    "Health Center Type Description",
    "Health Center Location Type Description",
    "Health Center Service Delivery Site Location Setting Description",
    "State and County Federal Information Processing Standard Code",
    "Geocoding Artifact Address Primary X Coordinate",
    "Geocoding Artifact Address Primary Y Coordinate",
}


class PrototypeInputError(ValueError):
    """Raised when an input does not match its pinned provenance or schema."""


def prototype_root() -> Path:
    return Path(__file__).resolve().parents[2]


def repository_root() -> Path:
    return prototype_root().parents[1]


def default_input_dir() -> Path:
    return prototype_root() / "inputs" / "lucas_county"


def default_network_dir() -> Path:
    return default_input_dir() / "network"


def default_output_dir() -> Path:
    return prototype_root() / "outputs" / "lucas_county"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PrototypeInputError(f"Unable to read valid JSON from {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PrototypeInputError(f"Expected a JSON object in {path}")
    return value


def _verify_file(path: Path, expected_bytes: int, expected_sha256: str) -> str:
    if not path.is_file():
        raise PrototypeInputError(f"Required source file is missing: {path}")
    actual_bytes = path.stat().st_size
    actual_sha256 = sha256_file(path)
    if actual_bytes != expected_bytes:
        raise PrototypeInputError(
            f"Source size mismatch for {path.name}: expected {expected_bytes}, got {actual_bytes}"
        )
    if actual_sha256 != expected_sha256:
        raise PrototypeInputError(
            f"Source SHA-256 mismatch for {path.name}: expected {expected_sha256}, got {actual_sha256}"
        )
    return actual_sha256


def _float_coordinate(value: str, name: str, minimum: float, maximum: float) -> float:
    try:
        coordinate = float(value)
    except (TypeError, ValueError) as exc:
        raise PrototypeInputError(f"Invalid {name} coordinate: {value!r}") from exc
    if not math.isfinite(coordinate) or not minimum <= coordinate <= maximum:
        raise PrototypeInputError(f"Out-of-range {name} coordinate: {value!r}")
    return coordinate


def select_facilities(rows: Iterable[Mapping[str, str]]) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for row in rows:
        if (
            row.get("Site State Abbreviation", "").strip() != "OH"
            or row.get(
                "State and County Federal Information Processing Standard Code", ""
            ).strip()
            != COUNTY_FIPS
            or row.get("Site Status Description", "").strip() != "Active"
            or row.get("Health Center Type", "").strip() != FQHC_TYPE
            or row.get("Health Center Type Description", "").strip() != SITE_CLASSIFICATION
        ):
            continue

        facility_id = row.get("BPHC Assigned Number", "").strip()
        if not facility_id:
            raise PrototypeInputError("Selected service site has no BPHC Assigned Number")
        if facility_id in seen_ids:
            raise PrototypeInputError(f"Duplicate selected facility identifier: {facility_id}")
        seen_ids.add(facility_id)

        longitude = _float_coordinate(
            row.get("Geocoding Artifact Address Primary X Coordinate", ""),
            "longitude",
            -180,
            180,
        )
        latitude = _float_coordinate(
            row.get("Geocoding Artifact Address Primary Y Coordinate", ""),
            "latitude",
            -90,
            90,
        )
        location_type = row.get("Health Center Location Type Description", "").strip()
        if location_type not in {"Permanent", "Seasonal", "Mobile"}:
            raise PrototypeInputError(
                f"Unexpected current HRSA location type for {facility_id}: {location_type!r}"
            )

        selected.append(
            {
                "facility_id": facility_id,
                "site_name": row.get("Site Name", "").strip() or None,
                "location_type": location_type,
                "location_setting": row.get(
                    "Health Center Service Delivery Site Location Setting Description", ""
                ).strip()
                or None,
                "latitude": latitude,
                "longitude": longitude,
            }
        )

    if not selected:
        raise PrototypeInputError("The approved active Lucas County FQHC Service Site selection is empty")
    return selected


def load_facilities(
    input_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    input_dir = input_dir or default_input_dir()
    source_path = input_dir / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
    manifest_path = input_dir / "hrsa_source_manifest.json"
    manifest = _read_json(manifest_path)
    source = manifest["source"]
    source_hash = _verify_file(source_path, source["bytes"], source["sha256"])

    with source_path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file)
        header = next(reader, None)
        if not header:
            raise PrototypeInputError("HRSA CSV is empty")
        if header[-1] == "":
            header = header[:-1]
        if len(header) != len(set(header)) or not REQUIRED_HRSA_COLUMNS.issubset(header):
            raise PrototypeInputError("HRSA CSV header does not match the reviewed schema")

        source_rows = []
        for line_number, values in enumerate(reader, start=2):
            if len(values) != len(header):
                raise PrototypeInputError(
                    f"HRSA CSV row {line_number} has {len(values)} cells; expected {len(header)}"
                )
            source_rows.append(dict(zip(header, values)))

    expected_source_records = manifest["selection"]["counts"]["source_records"]
    if len(source_rows) != expected_source_records:
        raise PrototypeInputError(
            f"HRSA record count mismatch: expected {expected_source_records}, got {len(source_rows)}"
        )

    facilities = select_facilities(source_rows)
    counts = manifest["selection"]["counts"]
    expected_count = counts["lucas_county_fqhc_service_sites_with_valid_coordinates"]
    if len(facilities) != expected_count:
        raise PrototypeInputError(
            f"Selected facility count mismatch: expected {expected_count}, got {len(facilities)}"
        )
    ids = {facility["facility_id"] for facility in facilities}
    if len(ids) != counts["lucas_county_selected_unique_bphc_identifiers"]:
        raise PrototypeInputError("HRSA BPHC identifier uniqueness check failed")

    location_type_counts = dict(sorted(Counter(f["location_type"] for f in facilities).items()))
    if location_type_counts != manifest["selection"]["lucas_county_selected_location_type_counts"]:
        raise PrototypeInputError("HRSA location-type counts do not match the reviewed manifest")
    coordinate_pairs = {(f["longitude"], f["latitude"]) for f in facilities}
    if len(coordinate_pairs) != counts["lucas_county_selected_unique_coordinate_pairs"]:
        raise PrototypeInputError("HRSA coordinate-group count does not match the reviewed manifest")

    provenance = {
        "source_url": source["url"],
        "source_filename": source["original_filename"],
        "retrieved_started_utc": source["retrieved_started_utc"],
        "retrieved_completed_utc": source["retrieved_completed_utc"],
        "bytes": source["bytes"],
        "sha256": source_hash,
        "source_record_count": expected_source_records,
        "selected_record_count": len(facilities),
        "selected_unique_facility_ids": len(ids),
        "selected_unique_coordinate_pairs": len(coordinate_pairs),
        "duplicate_coordinate_groups": counts["lucas_county_duplicate_coordinate_groups"],
        "excess_records_at_duplicate_coordinates": counts[
            "lucas_county_excess_records_at_duplicate_coordinates"
        ],
        "coordinate_deduplication": manifest["selection"]["deduplication"][
            "coordinate_policy"
        ],
        "selected_location_type_counts": location_type_counts,
        "vintage_label": manifest["vintage_label"],
        "classification": {
            "site_status": "Active",
            "health_center_type": FQHC_TYPE,
            "health_center_type_description": SITE_CLASSIFICATION,
            "county_fips": COUNTY_FIPS,
        },
    }
    return facilities, provenance


def load_demand_locations(
    input_dir: Path | None = None,
    repo_root: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    input_dir = input_dir or default_input_dir()
    repo_root = repo_root or repository_root()
    manifest = _read_json(input_dir / "acs_source_manifest.json")
    source = manifest["source"]
    acs_path = input_dir / source["original_filename"]
    acs_hash = _verify_file(acs_path, source["bytes"], source["sha256"])

    demand_info = manifest["derived_input"]
    demand_path = input_dir / demand_info["path"]
    demand_hash = _verify_file(demand_path, demand_info["bytes"], demand_info["sha256"])

    coordinate_info = manifest["study_area"]["coordinate_source"]
    coordinate_path = repo_root / coordinate_info["path"]
    _verify_file(coordinate_path, coordinate_path.stat().st_size, coordinate_info["sha256"])
    geography = _read_json(coordinate_path)
    areas = [
        feature
        for feature in geography.get("features", [])
        if str(feature.get("properties", {}).get("county_fips", "")) == COUNTY_FIPS
    ]
    area_by_zcta = {
        str(feature["properties"]["zcta5"]): feature["properties"] for feature in areas
    }

    demand_document = _read_json(demand_path)
    locations = demand_document.get("demand_locations")
    if not isinstance(locations, list):
        raise PrototypeInputError("Demand input must contain a demand_locations array")
    expected_count = manifest["study_area"]["zcta_count"]
    if len(areas) != expected_count or len(locations) != expected_count:
        raise PrototypeInputError(
            f"Expected {expected_count} Lucas County ZCTA locations and source features"
        )

    zctas = [str(location.get("zcta5", "")) for location in locations]
    if len(set(zctas)) != len(zctas) or set(zctas) != set(area_by_zcta):
        raise PrototypeInputError("Demand ZCTAs are missing, duplicated, or outside the study area")

    selected_acs: dict[str, tuple[int, int]] = {}
    source_record_count = 0
    zcta_record_count = 0
    with acs_path.open(encoding="utf-8") as file:
        header = file.readline().rstrip("\r\n").split("|")
        if header != ["GEO_ID", "B01003_E001", "B01003_M001"]:
            raise PrototypeInputError(f"Unexpected ACS table columns: {header}")
        for line in file:
            source_record_count += 1
            values = line.rstrip("\r\n").split("|")
            if len(values) != 3:
                raise PrototypeInputError(f"Malformed ACS row at source record {source_record_count}")
            geoid = values[0]
            if geoid.startswith("860Z200US"):
                zcta_record_count += 1
                zcta = geoid[-5:]
                if zcta in area_by_zcta:
                    if zcta in selected_acs:
                        raise PrototypeInputError(f"Duplicate ACS record for ZCTA {zcta}")
                    try:
                        selected_acs[zcta] = (int(values[1]), int(values[2]))
                    except ValueError as exc:
                        raise PrototypeInputError(f"Invalid ACS estimate for ZCTA {zcta}") from exc

    if source_record_count != source["record_count_excluding_header"]:
        raise PrototypeInputError("ACS source record count does not match its manifest")
    if zcta_record_count != source["zcta_record_count"]:
        raise PrototypeInputError("ACS ZCTA record count does not match its manifest")
    if set(selected_acs) != set(area_by_zcta):
        raise PrototypeInputError("ACS B01003 does not contain every study-area ZCTA")

    validated_locations: list[dict[str, Any]] = []
    for location in locations:
        zcta = str(location["zcta5"])
        area = area_by_zcta[zcta]
        latitude = _float_coordinate(str(location["latitude"]), "latitude", -90, 90)
        longitude = _float_coordinate(str(location["longitude"]), "longitude", -180, 180)
        estimate, margin_of_error = selected_acs[zcta]
        if (
            estimate < 0
            or location.get("population_estimate") != estimate
            or location.get("population_margin_of_error") != margin_of_error
            or location.get("latitude") != area["centroid_lat"]
            or location.get("longitude") != area["centroid_lon"]
            or location.get("county_fips") != COUNTY_FIPS
        ):
            raise PrototypeInputError(f"Demand input does not match source records for ZCTA {zcta}")
        validated_locations.append(
            {
                "zcta5": zcta,
                "county_fips": COUNTY_FIPS,
                "latitude": latitude,
                "longitude": longitude,
                "population_estimate": estimate,
                "population_margin_of_error": margin_of_error,
            }
        )

    population_sum = sum(location["population_estimate"] for location in validated_locations)
    if population_sum != manifest["study_area"]["sum_of_zcta_population_estimates"]:
        raise PrototypeInputError("Population estimate sum does not match its manifest")

    provenance = {
        "dataset": manifest["dataset"],
        "source_url": source["url"],
        "source_filename": source["original_filename"],
        "retrieved_started_utc": source["retrieved_started_utc"],
        "retrieved_completed_utc": source["retrieved_completed_utc"],
        "bytes": source["bytes"],
        "sha256": acs_hash,
        "record_count": source_record_count,
        "selected_zcta_count": len(validated_locations),
        "population_table": "B01003",
        "population_estimate_field": "B01003_E001",
        "population_margin_of_error_field": "B01003_M001",
        "population_estimate_sum": population_sum,
        "demand_locations_filename": demand_info["path"],
        "demand_locations_sha256": demand_hash,
        "coordinate_source": coordinate_info,
    }
    return validated_locations, provenance


def _metric_graph_crs(graph: Any) -> CRS:
    raw_crs = graph.graph.get("crs")
    if raw_crs is None:
        raise PrototypeInputError("Network graph has no CRS")
    crs = CRS.from_user_input(raw_crs)
    if not crs.is_projected or not crs.axis_info or not math.isclose(
        crs.axis_info[0].unit_conversion_factor, 1.0
    ):
        raise PrototypeInputError("Network graph must use a projected CRS with meter units")
    return crs


def snap_locations(
    graph: Any,
    locations: list[dict[str, Any]],
    max_distance_m: float,
) -> list[dict[str, Any]]:
    if max_distance_m <= 0 or not math.isfinite(max_distance_m):
        raise ValueError("Maximum snap distance must be a positive finite number")
    if not locations:
        return []

    crs = _metric_graph_crs(graph)
    points = gpd.GeoDataFrame(
        {"index": list(range(len(locations)))},
        geometry=[Point(location["longitude"], location["latitude"]) for location in locations],
        crs="EPSG:4326",
    ).to_crs(crs)
    nearest_nodes = ox.distance.nearest_nodes(
        graph,
        X=points.geometry.x.to_list(),
        Y=points.geometry.y.to_list(),
    )
    if not hasattr(nearest_nodes, "__iter__"):
        nearest_nodes = [nearest_nodes]

    results = []
    for location, raw_node_id in zip(locations, nearest_nodes):
        node_id = int(raw_node_id)
        node = graph.nodes[node_id]
        projected = points.geometry.iloc[len(results)]
        distance = math.hypot(float(node["x"]) - projected.x, float(node["y"]) - projected.y)
        results.append(
            {
                "node_id": node_id,
                "distance_m": distance,
                "status": "snapped" if distance <= max_distance_m else "failed",
            }
        )
    return results


def haversine_distance_m(
    latitude_a: float,
    longitude_a: float,
    latitude_b: float,
    longitude_b: float,
) -> float:
    lat_a = math.radians(latitude_a)
    lat_b = math.radians(latitude_b)
    delta_lat = lat_b - lat_a
    delta_lon = math.radians(longitude_b - longitude_a)
    haversine = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(haversine)))


def analyze_locations(
    graph: Any,
    facilities: list[dict[str, Any]],
    demand_locations: list[dict[str, Any]],
    settings: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    method = {
        "origin_snap_distance_limit_m": 1000,
        "facility_snap_distance_limit_m": 500,
        "network_cost_cutoff_m": 100_000,
        "edge_weight": "length",
        "network_type": "drive",
    }
    if settings:
        method.update(settings)
    _metric_graph_crs(graph)
    if not facilities or not demand_locations:
        raise PrototypeInputError("At least one facility and one demand location are required")
    if len({facility["facility_id"] for facility in facilities}) != len(facilities):
        raise PrototypeInputError("Facility IDs must be unique")
    if len({location["zcta5"] for location in demand_locations}) != len(demand_locations):
        raise PrototypeInputError("Demand ZCTA IDs must be unique")
    if method["network_cost_cutoff_m"] <= 0:
        raise ValueError("Network cost cutoff must be positive")

    facility_snap_results = snap_locations(
        graph, facilities, float(method["facility_snap_distance_limit_m"])
    )
    origin_snap_results = snap_locations(
        graph, demand_locations, float(method["origin_snap_distance_limit_m"])
    )
    facility_audit = []
    snapped_facilities = []
    for facility, snap in zip(facilities, facility_snap_results):
        audit = {
            "facility_id": facility["facility_id"],
            "location_type": facility["location_type"],
            "snap_distance_m": snap["distance_m"],
            "snap_status": snap["status"],
        }
        facility_audit.append(audit)
        if snap["status"] == "snapped":
            snapped_facilities.append(facility)
    if not snapped_facilities:
        raise PrototypeInputError("No facility passed the configured network snapping limit")

    routed_origins = [
        (location, snap)
        for location, snap in zip(demand_locations, origin_snap_results)
        if snap["status"] == "snapped"
    ]
    route_by_zcta: dict[str, tuple[float, str]] = {}
    if routed_origins:
        origin_frame = gpd.GeoDataFrame(
            {
                "zcta5": [location["zcta5"] for location, _ in routed_origins],
                "geometry": [
                    Point(location["longitude"], location["latitude"])
                    for location, _ in routed_origins
                ],
            },
            geometry="geometry",
            crs="EPSG:4326",
        )
        facility_frame = gpd.GeoDataFrame(
            {
                "facility_id": [facility["facility_id"] for facility in snapped_facilities],
                "category": [FACILITY_CATEGORY] * len(snapped_facilities),
                "geometry": [
                    Point(facility["longitude"], facility["latitude"])
                    for facility in snapped_facilities
                ],
            },
            geometry="geometry",
            crs="EPSG:4326",
        )
        nearest = compute_nearest_poi_cost(
            graph,
            origin_frame,
            facility_frame,
            max_cost=float(method["network_cost_cutoff_m"]),
            cost_attr=str(method["edge_weight"]),
            id_col="zcta5",
            category_col="category",
            poi_id_col="facility_id",
            max_distance_from_graph=float(method["origin_snap_distance_limit_m"]),
            output="list",
            show_progress=False,
        )
        nearest_column = f"nearest_pois_{FACILITY_CATEGORY}"
        for _, row in nearest.iterrows():
            pairs = row[nearest_column]
            if pairs:
                cost, facility_id = pairs[0]
                route_by_zcta[str(row["zcta5"])] = (float(cost), str(facility_id))

    facilities_by_id = {facility["facility_id"]: facility for facility in facilities}
    origin_results = []
    for location, snap in zip(demand_locations, origin_snap_results):
        straight_nearest = min(
            facilities,
            key=lambda facility: (
                haversine_distance_m(
                    location["latitude"],
                    location["longitude"],
                    facility["latitude"],
                    facility["longitude"],
                ),
                facility["facility_id"],
            ),
        )
        straight_nearest_distance = haversine_distance_m(
            location["latitude"],
            location["longitude"],
            straight_nearest["latitude"],
            straight_nearest["longitude"],
        )
        result: dict[str, Any] = {
            "zcta5": location["zcta5"],
            "population_estimate": location["population_estimate"],
            "population_margin_of_error": location["population_margin_of_error"],
            "origin_snap_distance_m": snap["distance_m"],
            "straight_line_nearest_facility_id": straight_nearest["facility_id"],
            "straight_line_nearest_facility_distance_m": straight_nearest_distance,
        }

        if snap["status"] == "failed":
            result["network_status"] = "origin_snap_failed"
        elif location["zcta5"] not in route_by_zcta:
            result["network_status"] = "unreachable_within_cost_cutoff"
        else:
            network_distance, facility_id = route_by_zcta[location["zcta5"]]
            facility = facilities_by_id[facility_id]
            facility_snap = next(
                audit for audit in facility_audit if audit["facility_id"] == facility_id
            )
            straight_line_same_destination = haversine_distance_m(
                location["latitude"],
                location["longitude"],
                facility["latitude"],
                facility["longitude"],
            )
            snap_connector_distance = snap["distance_m"] + facility_snap["snap_distance_m"]
            point_to_point_network_distance = network_distance + snap_connector_distance
            result.update(
                {
                    "network_status": "reachable",
                    "network_nearest_facility_id": facility_id,
                    "network_nearest_facility_location_type": facility["location_type"],
                    "facility_snap_distance_m": facility_snap["snap_distance_m"],
                    "network_path_distance_m": network_distance,
                    "snap_connector_distance_m": snap_connector_distance,
                    "network_distance_including_snap_connectors_m": point_to_point_network_distance,
                    "straight_line_distance_to_same_facility_m": straight_line_same_destination,
                    "network_to_straight_line_ratio": (
                        point_to_point_network_distance / straight_line_same_destination
                        if straight_line_same_destination > 0
                        else None
                    ),
                }
            )
        origin_results.append(result)

    total_population = sum(row["population_estimate"] for row in origin_results)
    reachable = [row for row in origin_results if row["network_status"] == "reachable"]
    reachable_population = sum(row["population_estimate"] for row in reachable)

    def weighted_mean(field: str) -> float | None:
        if not reachable_population:
            return None
        return sum(
            row["population_estimate"] * row[field] for row in reachable
        ) / reachable_population

    weighted_network_with_connectors = weighted_mean(
        "network_distance_including_snap_connectors_m"
    )
    weighted_straight_line = weighted_mean("straight_line_distance_to_same_facility_m")
    summary = {
        "origin_count": len(origin_results),
        "reachable_origin_count": len(reachable),
        "origin_snap_failed_count": sum(
            row["network_status"] == "origin_snap_failed" for row in origin_results
        ),
        "unreachable_within_cost_cutoff_count": sum(
            row["network_status"] == "unreachable_within_cost_cutoff"
            for row in origin_results
        ),
        "facility_count": len(facilities),
        "facility_snap_succeeded_count": sum(
            item["snap_status"] == "snapped" for item in facility_audit
        ),
        "facility_snap_failed_count": sum(
            item["snap_status"] == "failed" for item in facility_audit
        ),
        "total_population_estimate": total_population,
        "reachable_population_estimate": reachable_population,
        "population_reachability_pct": (
            100 * reachable_population / total_population if total_population > 0 else None
        ),
        "population_weighted_network_path_distance_m": weighted_mean("network_path_distance_m"),
        "population_weighted_network_distance_including_snap_connectors_m": weighted_network_with_connectors,
        "population_weighted_straight_line_same_destination_m": weighted_straight_line,
        "population_weighted_network_to_straight_line_ratio": (
            weighted_network_with_connectors / weighted_straight_line
            if weighted_network_with_connectors is not None
            and weighted_straight_line is not None
            and weighted_straight_line > 0
            else None
        ),
    }
    return {
        "summary": summary,
        "facility_snap_audit": facility_audit,
        "origin_results": origin_results,
        "method_settings": method,
    }


def _network_graph_id(graph_files: dict[str, dict[str, Any]], settings: Mapping[str, Any]) -> str:
    physical_settings = {key: settings[key] for key in NETWORK_BUILD_SETTINGS}
    return hashlib.sha256(
        canonical_json_bytes({"files": graph_files, "build_settings": physical_settings})
    ).hexdigest()


def build_network_archive(
    network_dir: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    network_dir = network_dir or default_network_dir()
    repo_root = repo_root or repository_root()
    if network_dir.exists() and any(network_dir.iterdir()):
        raise FileExistsError(f"Refusing to overwrite existing network archive: {network_dir}")

    input_dir = default_input_dir()
    acs_manifest = _read_json(input_dir / "acs_source_manifest.json")
    area_source = acs_manifest["study_area"]["coordinate_source"]
    area_path = repo_root / area_source["path"]
    _verify_file(area_path, area_path.stat().st_size, area_source["sha256"])
    area = gpd.read_file(area_path)
    area = area[area["county_fips"].astype(str) == COUNTY_FIPS].copy()
    if len(area) != acs_manifest["study_area"]["zcta_count"] or area.crs is None:
        raise PrototypeInputError("Study-area geometry does not match the reviewed ZCTA input")

    started = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    graph = build_network(
        area,
        city_epsg=NETWORK_BUILD_SETTINGS["city_epsg"],
        buffer_m=NETWORK_BUILD_SETTINGS["buffer_m"],
        network_type=NETWORK_BUILD_SETTINGS["network_type"],
        simplify=NETWORK_BUILD_SETTINGS["simplify"],
        retain_all=NETWORK_BUILD_SETTINGS["retain_all"],
        remove_isolates=NETWORK_BUILD_SETTINGS["remove_isolates"],
        undirected=NETWORK_BUILD_SETTINGS["undirected"],
        show_progress=True,
    )
    crs = _metric_graph_crs(graph)
    edges = list(graph.edges(keys=True, data=True))
    if not graph.number_of_nodes() or not edges:
        raise PrototypeInputError("AccessX returned an empty road graph")
    for _, _, _, data in edges:
        value = data.get("length")
        if value is None or not math.isfinite(float(value)) or float(value) < 0:
            raise PrototypeInputError("OSM drive graph contains an invalid edge length")

    network_dir.mkdir(parents=True, exist_ok=True)
    save_graph(
        graph,
        out_dir=network_dir,
        base_name=NETWORK_BASENAME,
        format="gpkg",
    )
    graph_files = {}
    for suffix in ("nodes", "edges"):
        filename = f"{NETWORK_BASENAME}_{suffix}_OSM.gpkg"
        path = network_dir / filename
        graph_files[filename] = {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
    completed = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")

    manifest = {
        "schema_version": 1,
        "graph_version": f"lucas-county-osm-drive-{completed[:10].replace('-', '')}",
        "graph_id": _network_graph_id(graph_files, NETWORK_BUILD_SETTINGS),
        "source": {
            "dataset": "OpenStreetMap",
            "retrieval_method": "AccessX build_network via OSMnx and the configured Overpass endpoint",
            "overpass_endpoint": str(ox.settings.overpass_url),
            "retrieved_started_utc": started,
            "retrieved_completed_utc": completed,
            "raw_osm_extract_archived": False,
            "reproduction_note": "The checksummed local AccessX GeoPackage graph is the analysis input; analysis does not issue a live OSM request.",
            "attribution": "© OpenStreetMap contributors; Open Database License (ODbL) 1.0",
        },
        "study_area": {
            "name": "Lucas County, Ohio",
            "county_fips": COUNTY_FIPS,
            "zcta_count": len(area),
            "geometry_source": area_source,
        },
        "build_settings": {
            **NETWORK_BUILD_SETTINGS,
            "routing_assumption": "Directed motor-vehicle road graph; shortest path by OSMnx edge length in meters.",
        },
        "software": {
            "accessx_upstream_commit": ACCESSX_COMMIT,
            "networkx_graph_type": type(graph).__name__,
            "graph_crs": crs.to_string(),
            "nodes": graph.number_of_nodes(),
            "directed_edges": graph.number_of_edges(),
        },
        "files": graph_files,
    }
    manifest_path = network_dir / "network_manifest.json"
    if manifest_path.exists():
        raise FileExistsError(f"Refusing to overwrite network manifest: {manifest_path}")
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def load_network_archive(
    network_dir: Path | None = None,
) -> tuple[Any, dict[str, Any], str]:
    network_dir = network_dir or default_network_dir()
    manifest = _read_json(network_dir / "network_manifest.json")
    for filename, details in manifest["files"].items():
        _verify_file(network_dir / filename, details["bytes"], details["sha256"])
    expected_graph_id = _network_graph_id(manifest["files"], manifest["build_settings"])
    if manifest.get("graph_id") != expected_graph_id:
        raise PrototypeInputError("Network graph identifier does not match its checksummed files")
    graph = load_graph(
        out_dir=network_dir,
        base_name=NETWORK_BASENAME,
        format="gpkg",
    )
    _metric_graph_crs(graph)
    if (
        graph.number_of_nodes() != manifest["software"]["nodes"]
        or graph.number_of_edges() != manifest["software"]["directed_edges"]
    ):
        raise PrototypeInputError("Loaded network graph counts do not match the archive manifest")
    for _, _, _, data in graph.edges(keys=True, data=True):
        value = data.get("length")
        if value is None or not math.isfinite(float(value)) or float(value) < 0:
            raise PrototypeInputError("Archived drive graph is missing valid edge lengths")
    return graph, manifest, sha256_file(network_dir / "network_manifest.json")


def load_analysis_inputs(
    input_dir: Path | None = None,
    repo_root: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    facilities, hrsa_provenance = load_facilities(input_dir)
    demands, acs_provenance = load_demand_locations(input_dir, repo_root)
    return facilities, hrsa_provenance, demands, acs_provenance


def make_run_document(
    analysis: dict[str, Any],
    hrsa_provenance: dict[str, Any],
    acs_provenance: dict[str, Any],
    network_manifest: dict[str, Any],
    network_manifest_sha256: str,
    generated_utc: str | None = None,
) -> dict[str, Any]:
    generated_utc = generated_utc or datetime.now(timezone.utc).isoformat(
        timespec="microseconds"
    ).replace("+00:00", "Z")
    identity = {
        "hrsa_sha256": hrsa_provenance["sha256"],
        "acs_sha256": acs_provenance["sha256"],
        "demand_locations_sha256": acs_provenance["demand_locations_sha256"],
        "network_graph_id": network_manifest["graph_id"],
        "network_manifest_sha256": network_manifest_sha256,
        "method_settings": analysis["method_settings"],
        "prototype_version": PROTOTYPE_VERSION,
        "analysis_code_sha256": sha256_file(Path(__file__)),
        "dependency_lock_sha256": sha256_file(prototype_root() / "uv.lock"),
        "accessx_commit": network_manifest["software"]["accessx_upstream_commit"],
    }
    run_id = hashlib.sha256(canonical_json_bytes(identity)).hexdigest()[:20]
    document = {
        "schema_version": 1,
        "run_id": f"lucas-network-{run_id}",
        "generated_utc": generated_utc,
        "study_area": {
            "name": "Lucas County, Ohio",
            "county_fips": COUNTY_FIPS,
            "demand_location_count": analysis["summary"]["origin_count"],
        },
        "source_provenance": {
            "hrsa_facilities": hrsa_provenance,
            "population_demand": acs_provenance,
            "network_graph": {
                "graph_version": network_manifest["graph_version"],
                "graph_id": network_manifest["graph_id"],
                "manifest_sha256": network_manifest_sha256,
                "source": network_manifest["source"],
                "software": network_manifest["software"],
                "files": network_manifest["files"],
            },
        },
        "software": {
            "prototype_version": PROTOTYPE_VERSION,
            "python_version": platform.python_version(),
            "accessx_upstream_commit": network_manifest["software"][
                "accessx_upstream_commit"
            ],
            "analysis_code_sha256": identity["analysis_code_sha256"],
            "dependency_lock_sha256": identity["dependency_lock_sha256"],
        },
        "methodology": {
            "network_metric": "Directed shortest-path edge length in meters, selected by AccessX compute_nearest_poi_cost.",
            "straight_line_metric": "Haversine distance between the same ZCTA origin and the network-selected facility; Earth radius 6,371,008.8 meters.",
            "origin_snap_distance_limit_m": analysis["method_settings"][
                "origin_snap_distance_limit_m"
            ],
            "facility_snap_distance_limit_m": analysis["method_settings"][
                "facility_snap_distance_limit_m"
            ],
            "network_cost_cutoff_m": analysis["method_settings"]["network_cost_cutoff_m"],
            "edge_weight": analysis["method_settings"]["edge_weight"],
            "population_weight": "2023 ACS 5-year B01003 total-population estimate for each complete ZCTA.",
            "facility_scope": "Active Lucas County FQHC records classified as Service Site; Permanent, Seasonal, and Mobile locations are retained and reported separately.",
            "two_step_floating_catchment_area": "Not calculated; supply-capacity and demand definitions have not been validated.",
            "network_distance_note": "AccessX route cost is between snapped graph nodes. Origin and facility snap connector distances are reported separately and also summed for a point-to-point approximation.",
        },
        "summary": analysis["summary"],
        "facility_snap_audit": analysis["facility_snap_audit"],
        "origin_results": analysis["origin_results"],
        "limitations": [
            "This is a drive-network distance prototype, not travel time, transit access, or realized healthcare access.",
            "HRSA records do not establish operating hours, service availability, appointment capacity, or seasonal/mobile schedules.",
            "Whole-ZCTA population estimates are weighted at ZCTA internal points; counts are not clipped to Lucas County boundaries.",
            "ACS margins of error are retained but are not propagated through the network summary.",
            "The road graph is an archived OpenStreetMap-derived snapshot; it may omit private roads, closures, turn restrictions, and other real-world routing constraints.",
            "Origins with failed snapping and origins with no route to a snapped facility within the stated cost cutoff are reported separately.",
        ],
    }
    canonical_json_bytes(document)
    return document


def render_comparison_report(document: Mapping[str, Any]) -> str:
    summary = document["summary"]
    location_types = document["source_provenance"]["hrsa_facilities"][
        "selected_location_type_counts"
    ]

    def format_km(value: float | None) -> str:
        return "N/A" if value is None else f"{value / 1000:.3f} km"

    def format_ratio(value: float | None) -> str:
        return "N/A" if value is None else f"{value:.3f}x"

    lines = [
        "# Lucas County Network Accessibility Prototype",
        "",
        f"- **Run ID:** `{document['run_id']}`",
        f"- **Generated (UTC):** `{document['generated_utc']}`",
        "- **Study area:** Lucas County, Ohio (FIPS 39095); 26 2020 Census ZCTAs",
        "- **HRSA vintage:** New HRSA CSV retrieved 2026-12-15; not the November 11, 2026 snapshot",
        f"- **OSM graph:** `{document['source_provenance']['network_graph']['graph_version']}`",
        "",
        "## Summary",
        "",
        "| Measure | Result |",
        "|---|---:|",
        f"| ZCTA origins | {summary['origin_count']} |",
        f"| Network-reachable origins | {summary['reachable_origin_count']} |",
        f"| Origin snap failures | {summary['origin_snap_failed_count']} |",
        f"| No route within cost cutoff | {summary['unreachable_within_cost_cutoff_count']} |",
        f"| HRSA facilities | {summary['facility_count']} |",
        f"| Facility snap failures | {summary['facility_snap_failed_count']} |",
        f"| Facility location types (Permanent / Seasonal / Mobile) | "
        f"{location_types.get('Permanent', 0)} / {location_types.get('Seasonal', 0)} / "
        f"{location_types.get('Mobile', 0)} |",
        f"| Demand population estimate | {summary['total_population_estimate']:,} |",
        f"| Reachable demand population | {summary['reachable_population_estimate']:,} "
        f"({summary['population_reachability_pct']:.2f}%) |",
        f"| Population-weighted network path distance | {format_km(summary['population_weighted_network_path_distance_m'])} |",
        f"| Population-weighted network distance including snap connectors | "
        f"{format_km(summary['population_weighted_network_distance_including_snap_connectors_m'])} |",
        f"| Population-weighted straight-line distance to same network-selected facility | "
        f"{format_km(summary['population_weighted_straight_line_same_destination_m'])} |",
        f"| Network + snap / same-destination straight-line distance ratio | "
        f"{format_ratio(summary['population_weighted_network_to_straight_line_ratio'])} |",
        "",
        "Weighted distance summaries use reachable ZCTAs only; the separately reported reachable-population percentage uses all ZCTA population estimates.",
        "",
        "## Origin-level comparison",
        "",
        "The straight-line comparison in the final column uses the same destination selected by network routing. An independent straight-line-nearest facility is also included for context.",
        "",
        "| ZCTA | Population | Network status | Network-selected facility | Network path (km) | Snap connectors (km) | Network + snaps (km) | Straight line to same facility (km) | Straight-line nearest (km) |",
        "|---|---:|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in document["origin_results"]:
        if row["network_status"] == "reachable":
            values = (
                row["network_nearest_facility_id"],
                row["network_path_distance_m"] / 1000,
                row["snap_connector_distance_m"] / 1000,
                row["network_distance_including_snap_connectors_m"] / 1000,
                row["straight_line_distance_to_same_facility_m"] / 1000,
            )
            formatted = [values[0], *(f"{value:.3f}" for value in values[1:])]
        else:
            formatted = ["N/A", "N/A", "N/A", "N/A", "N/A"]
        lines.append(
            f"| {row['zcta5']} | {row['population_estimate']:,} | {row['network_status']} | "
            f"{formatted[0]} | {formatted[1]} | {formatted[2]} | {formatted[3]} | {formatted[4]} | "
            f"{row['straight_line_nearest_facility_distance_m'] / 1000:.3f} |"
        )

    lines.extend(
        [
            "",
            "## Method and limitations",
            "",
            "- Directed OSM motor-vehicle graph; route cost is shortest-path distance using OSM edge `length` in meters. This is not travel time.",
            "- Origin and facility snapping use the configured maximum distances recorded in the machine-readable output. Failed facility snaps are audited independently from origin failures and network disconnection/cutoff.",
            "- Network path distance runs between snapped nodes. The off-network origin/facility connectors are not included in the AccessX route itself; the report provides both route-only and connector-inclusive totals.",
            "- Population weights use 2023 ACS 5-year B01003 total resident estimates at existing ZCTA internal points. Full-ZCTA counts are not county-clipped; ACS margins of error are retained but not propagated.",
            "- Permanent, Seasonal, and Mobile locations remain separate in the HRSA provenance and facility snap audit. The data do not establish that a listed facility is open at the travel date.",
            "- No 2SFCA/E2SFCA measure was calculated because facility capacity and demand definitions are not validated.",
            "- OSM attribution: © OpenStreetMap contributors, ODbL 1.0.",
            "",
            "## Decisions for research review",
            "",
            "- Confirm the origin/facility snap tolerances and the 100 km network-cost cutoff.",
            "- Confirm whether and how seasonal/mobile sites should be interpreted for specific travel dates or service schedules.",
            "- Confirm whether complete-ZCTA population weights are acceptable or whether county-clipped demand is required.",
            "- Confirm whether driving distance is the appropriate first transport mode; no transit or travel-time claim is made.",
            "",
        ]
    )
    return "\n".join(lines)
