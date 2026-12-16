from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import platform
import tempfile
import urllib.request
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
import pandas as pd
from matplotlib.collections import LineCollection
from pyproj import CRS, Transformer
from shapely.geometry import LineString, Point, box, mapping, shape
from shapely.ops import transform, unary_union

from accessbridge_network_prototype.analysis import (
    COUNTY_FIPS,
    PrototypeInputError,
    canonical_json_bytes,
    default_input_dir,
    default_network_dir,
    default_output_dir,
    load_analysis_inputs,
    load_network_archive,
    prototype_root,
    repository_root,
    sha256_file,
)
from accessbridge_network_prototype.sensitivity import (
    BASELINE_SNAP_SETTINGS,
    FACILITY_SCENARIOS,
    SNAP_THRESHOLDS_M,
    summarize_distribution,
)


ENGINE_VERSION = "2.0.0"
GEOGRAPHY_DIR = prototype_root() / "inputs" / "lucas_county" / "engine_v2" / "geography"
ENGINE_OUTPUT_ROOT = default_output_dir() / "engine_v2"
SOURCES: dict[str, dict[str, str]] = {
    "gazetteer": {
        "filename": "2020_Gaz_zcta_national.zip",
        "url": "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2020_Gazetteer/2020_Gaz_zcta_national.zip",
        "sha256": "335402fb16b41303a3760f8956d2af005bbd6919b8dc6f4a96048af0005957a6",
    },
    "county_relationship": {
        "filename": "tab20_zcta520_county20_natl.txt",
        "url": "https://www2.census.gov/geo/docs/maps-data/data/rel2020/zcta520/tab20_zcta520_county20_natl.txt",
        "sha256": "3ed41278d637dc249e0323306f68be8a6c234e3090f4de88ef328dee71aeaaaf",
    },
    "zcta_boundaries": {
        "filename": "tl_2020_us_zcta520.zip",
        "url": "https://www2.census.gov/geo/tiger/TIGER2020/ZCTA520/tl_2020_us_zcta520.zip",
        "sha256": "fb91d692a3140a366aa0c188f081f44cc860cccd693859858f997cf14afead9b",
    },
    "county_boundaries": {
        "filename": "tl_2020_us_county.zip",
        "url": "https://www2.census.gov/geo/tiger/TIGER2020/COUNTY/tl_2020_us_county.zip",
        "sha256": "a490d33145b8cd308b0b53113d4bb31575b84a2b4cf6ec28fa5855be37559d8d",
    },
}
ROAD_EXCLUSIONS = {
    "bridleway",
    "bus_guideway",
    "cycleway",
    "footway",
    "pedestrian",
    "path",
    "steps",
}
DRIVABLE_HIGHWAYS = {
    "living_street",
    "motorway",
    "motorway_link",
    "primary",
    "primary_link",
    "residential",
    "road",
    "secondary",
    "secondary_link",
    "service",
    "tertiary",
    "tertiary_link",
    "track",
    "trunk",
    "trunk_link",
    "unclassified",
}
CONNECTOR_WARNING_M = 250.0
CONNECTOR_LIMIT_M = 1000.0
NETWORK_COST_CUTOFF_M = 100_000.0
METRIC_CRS = "EPSG:26917"
EARTH_RADIUS_M = 6_371_008.8


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def engine_run_identifier(
    settings: Mapping[str, Any], input_checksums: Mapping[str, str]
) -> str:
    run_hash = hashlib.sha256(
        canonical_json_bytes(
            {
                "settings": settings,
                "input_checksums": input_checksums,
            }
        )
    ).hexdigest()[:20]
    return f"lucas-engine-v{ENGINE_VERSION}-{run_hash}"


def _load_json(path: Path) -> dict[str, Any]:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PrototypeInputError(f"Unable to load JSON {path}: {exc}") from exc
    if not isinstance(result, dict):
        raise PrototypeInputError(f"Expected a JSON object in {path}")
    return result


def _download(url: str, destination: Path) -> tuple[int, str, str]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    started = _utc_now()
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "AccessBridge reproducible research prototype"},
    )
    digest = hashlib.sha256()
    byte_count = 0
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            with destination.open("wb") as target:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    target.write(chunk)
                    digest.update(chunk)
                    byte_count += len(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return byte_count, digest.hexdigest(), started


def prepare_geography_inputs(geography_dir: Path = GEOGRAPHY_DIR) -> dict[str, Any]:
    """Fetch official 2020 Census references into an isolated, checksummed archive."""
    manifest_path = geography_dir / "geography_manifest.json"
    if manifest_path.exists():
        return validate_geography_archive(geography_dir)

    geography_dir.mkdir(parents=True, exist_ok=True)
    source_records: dict[str, Any] = {}
    for key, source in SOURCES.items():
        target = geography_dir / source["filename"]
        byte_count, checksum, started = _download(source["url"], target)
        expected = source["sha256"]
        if expected and checksum != expected:
            raise PrototypeInputError(
                f"Official Census {key} checksum mismatch: expected {expected}, got {checksum}"
            )
        source_records[key] = {
            "url": source["url"],
            "filename": source["filename"],
            "retrieved_started_utc": started,
            "retrieved_completed_utc": _utc_now(),
            "bytes": byte_count,
            "sha256": checksum,
            "publisher": "U.S. Census Bureau",
            "license": "U.S. Government work; public domain in the United States",
            "vintage": 2020,
        }

    manifest = {
        "schema_version": 1,
        "created_utc": _utc_now(),
        "geography_vintage": 2020,
        "metric_crs": METRIC_CRS,
        "sources": source_records,
        "purpose": (
            "Independent validation of the 26-ZCTA study definition, 2020 Gazetteer internal "
            "points, ZCTA-county land overlap, and archived study geometry using official "
            "2020 TIGER/Line ZCTA and county boundaries."
        ),
    }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return validate_geography_archive(geography_dir)


def validate_geography_archive(geography_dir: Path = GEOGRAPHY_DIR) -> dict[str, Any]:
    manifest = _load_json(geography_dir / "geography_manifest.json")
    if set(manifest.get("sources", {})) != set(SOURCES):
        raise PrototypeInputError("Geography manifest source list does not match the reviewed inputs")
    for key, source in manifest["sources"].items():
        path = geography_dir / source["filename"]
        if not path.is_file():
            raise PrototypeInputError(f"Archived geography input is missing: {path}")
        if path.stat().st_size != source["bytes"] or sha256_file(path) != source["sha256"]:
            raise PrototypeInputError(f"Archived geography checksum mismatch: {path.name}")
        expected = SOURCES[key]["sha256"]
        if not expected or source["sha256"] != expected:
            raise PrototypeInputError(f"Geography manifest does not match reviewed {key} source")
    return manifest


def _extract_shapefile(archive: Path, destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        source.extractall(destination)
    shapefiles = list(destination.glob("*.shp"))
    if len(shapefiles) != 1:
        raise PrototypeInputError(
            f"Expected exactly one shapefile in {archive.name}; found {len(shapefiles)}"
        )
    return shapefiles[0]


def _read_gazetteer(path: Path) -> dict[str, dict[str, Any]]:
    with zipfile.ZipFile(path) as archive:
        txt_files = [name for name in archive.namelist() if name.lower().endswith(".txt")]
        if len(txt_files) != 1:
            raise PrototypeInputError("2020 ZCTA Gazetteer archive has an unexpected file list")
        frame = pd.read_csv(io.BytesIO(archive.read(txt_files[0])), sep="\t", dtype=str)
    frame.columns = [str(column).strip() for column in frame.columns]
    required = {"GEOID", "INTPTLAT", "INTPTLONG"}
    if not required.issubset(frame.columns) or frame["GEOID"].duplicated().any():
        raise PrototypeInputError("2020 ZCTA Gazetteer schema or GEOID uniqueness is invalid")
    return {str(row["GEOID"]): row for _, row in frame.iterrows()}


def _read_relationship(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path, sep="|", dtype=str, encoding="utf-8-sig")
    frame.columns = [column.strip() for column in frame.columns]
    required = {"GEOID_ZCTA5_20", "GEOID_COUNTY_20", "AREALAND_PART", "AREALAND_ZCTA5_20"}
    if not required.issubset(frame.columns):
        raise PrototypeInputError("2020 ZCTA-county relationship file schema is invalid")
    frame["AREALAND_PART"] = pd.to_numeric(frame["AREALAND_PART"], errors="raise")
    frame["AREALAND_ZCTA5_20"] = pd.to_numeric(
        frame["AREALAND_ZCTA5_20"], errors="raise"
    )
    return frame


def validate_study_geography(
    demand_locations: Sequence[Mapping[str, Any]],
    geography_manifest: Mapping[str, Any],
    geography_dir: Path = GEOGRAPHY_DIR,
    local_geojson: Path | None = None,
) -> dict[str, Any]:
    """Validate source point coordinates, county assignment and local polygons."""
    local_geojson = local_geojson or (
        repository_root() / "frontend" / "public" / "ohio-research" / "study_areas.geojson"
    )
    local_doc = _load_json(local_geojson)
    if local_doc.get("type") != "FeatureCollection":
        raise PrototypeInputError("Study-area file must be a GeoJSON FeatureCollection")
    local_features = {}
    for feature in local_doc.get("features", []):
        properties = feature.get("properties", {})
        zcta = str(properties.get("zcta5", ""))
        if not zcta or zcta in local_features:
            raise PrototypeInputError(f"Missing or duplicate local study ZCTA: {zcta!r}")
        geometry = shape(feature.get("geometry"))
        if geometry.is_empty or geometry.geom_type not in {"Polygon", "MultiPolygon"}:
            raise PrototypeInputError(f"Invalid geometry type for ZCTA {zcta}")
        if not geometry.is_valid:
            raise PrototypeInputError(f"Invalid local study geometry for ZCTA {zcta}")
        if properties.get("county_fips") != COUNTY_FIPS:
            raise PrototypeInputError(f"Unexpected county assignment in local geometry: {zcta}")
        local_features[zcta] = (feature, geometry)

    zctas = {str(row["zcta5"]) for row in demand_locations}
    if len(demand_locations) != 26 or zctas != set(local_features):
        raise PrototypeInputError("Demand and local study geography must contain the same 26 ZCTAs")

    sources = geography_manifest["sources"]
    gazetteer = _read_gazetteer(geography_dir / sources["gazetteer"]["filename"])
    relationship = _read_relationship(
        geography_dir / sources["county_relationship"]["filename"]
    )
    zcta_shapes_dir = geography_dir / "extracted_zcta"
    county_shapes_dir = geography_dir / "extracted_county"
    zcta_shape_path = _extract_shapefile(
        geography_dir / sources["zcta_boundaries"]["filename"], zcta_shapes_dir
    )
    county_shape_path = _extract_shapefile(
        geography_dir / sources["county_boundaries"]["filename"], county_shapes_dir
    )
    official_zctas = gpd.read_file(zcta_shape_path)
    official_counties = gpd.read_file(county_shape_path)
    if official_zctas.crs is None or official_counties.crs is None:
        raise PrototypeInputError("Official Census geometry has no declared CRS")
    if CRS.from_user_input(official_zctas.crs).to_epsg() != 4269:
        raise PrototypeInputError(f"Unexpected official ZCTA CRS: {official_zctas.crs}")
    if CRS.from_user_input(official_counties.crs).to_epsg() != 4269:
        raise PrototypeInputError(f"Unexpected official county CRS: {official_counties.crs}")
    zcta_id_field = "ZCTA5CE20"
    if zcta_id_field not in official_zctas.columns or "GEOID" not in official_counties.columns:
        raise PrototypeInputError("Official Census geometry identifiers do not match expected schema")
    official_zctas[zcta_id_field] = (
        official_zctas[zcta_id_field].astype(str).str.zfill(5)
    )
    official_by_zcta = official_zctas.set_index(zcta_id_field)
    if len(official_by_zcta.index.unique()) != len(official_zctas):
        raise PrototypeInputError("Official Census ZCTA geometry has duplicate identifiers")
    missing = zctas - set(official_by_zcta.index)
    if missing:
        raise PrototypeInputError(f"Official ZCTA geometry missing study features: {sorted(missing)}")
    official_county_rows = official_counties[official_counties["GEOID"].astype(str) == COUNTY_FIPS]
    if len(official_county_rows) != 1:
        raise PrototypeInputError("Official Census county file does not contain one Lucas County")
    county_geometry_native = official_county_rows.geometry.iloc[0]
    county_to_metric = Transformer.from_crs(
        official_counties.crs, METRIC_CRS, always_xy=True
    )
    county_geom = transform(county_to_metric.transform, county_geometry_native)
    local_transformer = Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True)
    official_transformer = Transformer.from_crs(official_zctas.crs, METRIC_CRS, always_xy=True)

    rel_study = relationship[relationship["GEOID_ZCTA5_20"].isin(zctas)]
    overlap_by_zcta: dict[str, dict[str, Any]] = {}
    for zcta, group in rel_study.groupby("GEOID_ZCTA5_20"):
        areas = group.sort_values(
            ["AREALAND_PART", "GEOID_COUNTY_20"], ascending=[False, True]
        )
        total_land = float(areas["AREALAND_ZCTA5_20"].iloc[0])
        lucas_area = float(
            areas.loc[areas["GEOID_COUNTY_20"] == COUNTY_FIPS, "AREALAND_PART"].sum()
        )
        largest = areas.iloc[0]
        overlap_by_zcta[zcta] = {
            "county_intersection_count": len(group),
            "lucas_land_area_sqkm": lucas_area / 1_000_000,
            "zcta_land_area_sqkm": total_land / 1_000_000,
            "lucas_land_share_pct": 100 * lucas_area / total_land if total_land else None,
            "largest_overlap_county_fips": str(largest["GEOID_COUNTY_20"]),
            "assigned_to_lucas_by_largest_land_overlap": (
                str(largest["GEOID_COUNTY_20"]) == COUNTY_FIPS
            ),
        }
    if set(overlap_by_zcta) != zctas:
        raise PrototypeInputError("County relationship file does not cover every study ZCTA")

    geometry_rows = []
    gazetteer_rows = []
    for demand in demand_locations:
        zcta = str(demand["zcta5"])
        if zcta not in gazetteer:
            raise PrototypeInputError(f"2020 Gazetteer missing ZCTA {zcta}")
        gaz = gazetteer[zcta]
        gaz_lat = float(str(gaz["INTPTLAT"]).strip())
        gaz_lon = float(str(gaz["INTPTLONG"]).strip())
        point_matches = math.isclose(gaz_lat, float(demand["latitude"]), abs_tol=1e-6) and math.isclose(
            gaz_lon, float(demand["longitude"]), abs_tol=1e-6
        )
        local_feature, local_shape = local_features[zcta]
        gazetteer_inside_local = local_shape.covers(Point(gaz_lon, gaz_lat))
        gaz_point = Point(gaz_lon, gaz_lat)
        gaz_point_metric = transform(local_transformer.transform, gaz_point)
        official_row = official_by_zcta.loc[zcta]
        official_shape = shape(official_row.geometry)
        if not official_shape.is_valid:
            raise PrototypeInputError(f"Invalid official ZCTA geometry for {zcta}")
        local_metric = transform(local_transformer.transform, local_shape)
        official_metric = transform(official_transformer.transform, official_shape)
        if not local_metric.is_valid or not official_metric.is_valid:
            raise PrototypeInputError(f"Invalid projected geometry for ZCTA {zcta}")
        if local_metric.is_empty or official_metric.area <= 0:
            raise PrototypeInputError(f"Empty or zero-area geometry for ZCTA {zcta}")
        if not point_matches or not gazetteer_inside_local:
            raise PrototypeInputError(
                f"Study point mismatch or point outside local polygon for ZCTA {zcta}"
            )
        overlap = overlap_by_zcta[zcta]
        if not overlap["assigned_to_lucas_by_largest_land_overlap"]:
            raise PrototypeInputError(f"ZCTA {zcta} does not match Lucas largest-overlap selection")
        local_county_fips = str(local_feature["properties"].get("county_fips", ""))
        if local_county_fips != COUNTY_FIPS:
            raise PrototypeInputError(f"Local county assignment mismatch for ZCTA {zcta}")
        geometry_rows.append(
            {
                "zcta5": zcta,
                "local_crs": "EPSG:4326 (GeoJSON RFC 7946)",
                "official_zcta_crs": str(official_zctas.crs),
                "local_geometry_type": local_shape.geom_type,
                "official_geometry_type": official_shape.geom_type,
                "local_geometry_valid": local_shape.is_valid,
                "official_geometry_valid": official_shape.is_valid,
                "local_area_sqkm": local_metric.area / 1_000_000,
                "official_area_sqkm": official_metric.area / 1_000_000,
                "local_to_official_area_ratio": local_metric.area / official_metric.area,
                "symmetric_difference_pct_of_official_area": (
                    100 * local_metric.symmetric_difference(official_metric).area
                    / official_metric.area
                ),
                "hausdorff_distance_m": local_metric.hausdorff_distance(official_metric),
                "gazetteer_point_matches_demand": point_matches,
                "gazetteer_point_inside_local_geometry": gazetteer_inside_local,
                "gazetteer_point_inside_official_zcta": official_metric.covers(
                    gaz_point_metric
                ),
                "gazetteer_point_inside_lucas_county": county_geom.covers(
                    gaz_point_metric
                ),
                **overlap,
            }
        )
        gazetteer_rows.append(
            {
                "zcta5": zcta,
                "gazetteer_latitude": gaz_lat,
                "gazetteer_longitude": gaz_lon,
                "analysis_latitude": float(demand["latitude"]),
                "analysis_longitude": float(demand["longitude"]),
                "matches": point_matches,
            }
        )

    if not all(row["gazetteer_point_inside_lucas_county"] for row in geometry_rows):
        raise PrototypeInputError("At least one selected Gazetteer point is outside Lucas County")

    overlap_population = sum(
        int(demand["population_estimate"])
        for demand in demand_locations
        if overlap_by_zcta[str(demand["zcta5"])]["lucas_land_share_pct"] < 100
    )
    return {
        "study_area": {
            "name": "Lucas County, Ohio",
            "county_fips": COUNTY_FIPS,
            "zcta_count": len(demand_locations),
            "population_estimate_sum_complete_zctas": sum(
                int(row["population_estimate"]) for row in demand_locations
            ),
            "population_description": (
                "Sum of 2023 ACS 5-year total-population estimates for the 26 complete selected "
                "ZCTAs; not the population residing within Lucas County."
            ),
            "zctas_crossing_county_boundaries": sum(
                0 < row["lucas_land_share_pct"] < 100 for row in geometry_rows
            ),
            "complete_zcta_population_in_cross_boundary_zctas": overlap_population,
        },
        "source_checksums": {
            key: value["sha256"] for key, value in geography_manifest["sources"].items()
        },
        "gazetteer_coordinate_checks": gazetteer_rows,
        "zcta_geometry_checks": geometry_rows,
        "official_zcta_boundary_features": {
            str(row[zcta_id_field]): row.geometry
            for _, row in official_zctas[
                official_zctas[zcta_id_field].isin(zctas)
            ].iterrows()
        },
        "official_lucas_county_geometry": county_geom,
        "official_lucas_county_geometry_native": county_geometry_native,
        "summary": {
            "all_26_gazetteer_points_match_and_are_in_local_polygons": all(
                row["gazetteer_point_matches_demand"]
                and row["gazetteer_point_inside_local_geometry"]
                for row in geometry_rows
            ),
            "all_26_points_inside_official_lucas_county": all(
                row["gazetteer_point_inside_lucas_county"] for row in geometry_rows
            ),
            "largest_overlap_assignment_matches_all_26": all(
                row["assigned_to_lucas_by_largest_land_overlap"]
                for row in geometry_rows
            ),
            "local_polygons_valid_count": sum(
                row["local_geometry_valid"] for row in geometry_rows
            ),
            "official_polygons_valid_count": sum(
                row["official_geometry_valid"] for row in geometry_rows
            ),
            "maximum_local_official_symmetric_difference_pct": max(
                row["symmetric_difference_pct_of_official_area"]
                for row in geometry_rows
            ),
            "median_local_official_symmetric_difference_pct": float(
                np.median(
                    [
                        row["symmetric_difference_pct_of_official_area"]
                        for row in geometry_rows
                    ]
                )
            ),
        },
    }


def _edge_line(graph: nx.MultiDiGraph, u: Any, v: Any, data: Mapping[str, Any]) -> LineString:
    geometry = data.get("geometry")
    if geometry is None or geometry.is_empty:
        geometry = LineString(
            [(float(graph.nodes[u]["x"]), float(graph.nodes[u]["y"])),
             (float(graph.nodes[v]["x"]), float(graph.nodes[v]["y"]))]
        )
    if geometry.geom_type != "LineString" or geometry.length <= 0:
        raise PrototypeInputError(f"Invalid road edge geometry at {u!r}->{v!r}")
    ux, uy = float(graph.nodes[u]["x"]), float(graph.nodes[u]["y"])
    start = Point(geometry.coords[0])
    end = Point(geometry.coords[-1])
    if end.distance(Point(ux, uy)) < start.distance(Point(ux, uy)):
        geometry = LineString(list(geometry.coords)[::-1])
    return geometry


def _is_drivable(data: Mapping[str, Any]) -> bool:
    highway = data.get("highway")
    classes = highway if isinstance(highway, (list, tuple, set)) else [highway]
    normalized = {str(item).lower() for item in classes if item is not None}
    return bool(normalized.intersection(DRIVABLE_HIGHWAYS)) and not normalized.intersection(
        ROAD_EXCLUSIONS
    )


def build_edge_index(graph: nx.MultiDiGraph) -> tuple[gpd.GeoDataFrame, dict[tuple[Any, Any, Any], LineString]]:
    crs = CRS.from_user_input(graph.graph.get("crs"))
    if not crs.is_projected or not crs.axis_info or not math.isclose(
        crs.axis_info[0].unit_conversion_factor, 1
    ):
        raise PrototypeInputError("Archived network must use a projected CRS with meter units")
    records: list[dict[str, Any]] = []
    geometry_by_edge: dict[tuple[Any, Any, Any], LineString] = {}
    for u, v, key, data in graph.edges(keys=True, data=True):
        if not _is_drivable(data):
            continue
        if data.get("length") is None or not math.isfinite(float(data["length"])) or float(
            data["length"]
        ) < 0:
            raise PrototypeInputError(f"Road edge {u!r}->{v!r} has invalid length")
        line = _edge_line(graph, u, v, data)
        edge_key = (u, v, key)
        records.append({"u": u, "v": v, "key": key, "edge_key": edge_key, "geometry": line})
        geometry_by_edge[edge_key] = line
    if not records:
        raise PrototypeInputError("Archived network contains no eligible drivable edge geometries")
    return gpd.GeoDataFrame(records, geometry="geometry", crs=crs), geometry_by_edge


def snap_to_edges(
    locations: Sequence[Mapping[str, Any]],
    graph: nx.MultiDiGraph,
    edge_frame: gpd.GeoDataFrame,
    geometry_by_edge: Mapping[tuple[Any, Any, Any], LineString],
    max_distance_m: float,
    warning_distance_m: float = CONNECTOR_WARNING_M,
) -> list[dict[str, Any]]:
    """Snap WGS84 point records to the nearest eligible directed edge geometry."""
    if max_distance_m <= 0 or not math.isfinite(max_distance_m):
        raise ValueError("Maximum edge snap distance must be positive and finite")
    if warning_distance_m < 0 or not math.isfinite(warning_distance_m):
        raise ValueError("Connector warning distance must be finite and non-negative")
    points = gpd.GeoSeries(
        [Point(float(row["longitude"]), float(row["latitude"])) for row in locations],
        crs="EPSG:4326",
    ).to_crs(edge_frame.crs)
    spatial_index = edge_frame.sindex
    results: list[dict[str, Any]] = []
    for location, point in zip(locations, points):
        candidates, distances = spatial_index.nearest(
            point, return_all=True, return_distance=True
        )
        if len(candidates) == 0:
            raise PrototypeInputError("Spatial index returned no candidate road edge")
        candidate_indices = [int(index) for index in candidates[1]]
        candidate_indices.sort(
            key=lambda index: (
                edge_frame.iloc[index]["u"],
                edge_frame.iloc[index]["v"],
                str(edge_frame.iloc[index]["key"]),
            )
        )
        selected_index = candidate_indices[0]
        selected = edge_frame.iloc[selected_index]
        edge_key = selected["edge_key"]
        line = geometry_by_edge[edge_key]
        measure = float(line.project(point))
        snapped_point = line.interpolate(measure)
        connector_distance = float(point.distance(snapped_point))
        equivalent_reverse_edges = []
        for index in candidate_indices[1:]:
            candidate = edge_frame.iloc[index]
            candidate_key = candidate["edge_key"]
            if candidate["u"] != selected["v"] or candidate["v"] != selected["u"]:
                continue
            reverse_line = geometry_by_edge[candidate_key]
            reverse_measure = float(reverse_line.project(point))
            reverse_point = reverse_line.interpolate(reverse_measure)
            if (
                reverse_point.distance(snapped_point) <= 0.01
                and abs(float(point.distance(reverse_point)) - connector_distance) <= 0.01
            ):
                equivalent_reverse_edges.append(candidate_key)
        in_limit = connector_distance <= max_distance_m
        results.append(
            {
                "location_id": str(location.get("zcta5", location.get("facility_id"))),
                "edge_key": edge_key,
                "edge_u": edge_key[0],
                "edge_v": edge_key[1],
                "edge_key_id": edge_key[2],
                "equivalent_reverse_edge_keys": equivalent_reverse_edges,
                "edge_measure_m": measure,
                "edge_geometry_length_m": line.length,
                "edge_length_m": float(graph.edges[edge_key]["length"]),
                "snap_x": float(snapped_point.x),
                "snap_y": float(snapped_point.y),
                "connector_distance_m": connector_distance,
                "status": "snapped" if in_limit else "failed_snap",
                "warning": (
                    "connector_exceeds_review_threshold"
                    if connector_distance > warning_distance_m
                    else None
                ),
                "connection_validation": "straight_line_connector_unverified_for_barriers_or_driveway",
            }
        )
    return results


def _virtual_node_id(x: float, y: float) -> tuple[str, int, int]:
    return ("snap", round(x * 1000), round(y * 1000))


def build_split_graph(
    graph: nx.MultiDiGraph,
    snaps: Sequence[Mapping[str, Any]],
    geometry_by_edge: Mapping[tuple[Any, Any, Any], LineString],
) -> tuple[nx.MultiDiGraph, dict[str, Any]]:
    """Insert virtual nodes on directed edges at snapped line positions."""
    split = nx.MultiDiGraph()
    split.graph.update(graph.graph)
    for node, data in graph.nodes(data=True):
        split.add_node(node, **data)

    by_edge: dict[tuple[Any, Any, Any], list[dict[str, Any]]] = defaultdict(list)
    snap_node_by_location: dict[str, Any] = {}
    for snap in snaps:
        if snap["status"] != "snapped":
            continue
        edge_keys = [snap["edge_key"], *snap.get("equivalent_reverse_edge_keys", [])]
        shared_node_id = _virtual_node_id(snap["snap_x"], snap["snap_y"])
        for edge_key in edge_keys:
            line = geometry_by_edge[edge_key]
            measure = float(line.project(Point(snap["snap_x"], snap["snap_y"])))
            if measure <= 0.01:
                snap_node_by_location[str(snap["location_id"])] = edge_key[0]
                continue
            if line.length - measure <= 0.01:
                snap_node_by_location[str(snap["location_id"])] = edge_key[1]
                continue
            snap_node_by_location[str(snap["location_id"])] = shared_node_id
            by_edge[edge_key].append(
                {
                    "measure": measure,
                    "node_id": shared_node_id,
                    "x": float(snap["snap_x"]),
                    "y": float(snap["snap_y"]),
                }
            )

    event_at_edge: dict[tuple[Any, Any, Any], list[dict[str, Any]]] = {}
    for edge_key, events in by_edge.items():
        line = geometry_by_edge[edge_key]
        coalesced: list[dict[str, Any]] = []
        for event in sorted(events, key=lambda row: row["measure"]):
            if coalesced and abs(event["measure"] - coalesced[-1]["measure"]) <= 0.01:
                coalesced[-1]["node_id"] = min(
                    coalesced[-1]["node_id"], event["node_id"], key=str
                )
                continue
            coalesced.append(event)
        event_at_edge[edge_key] = coalesced

    for u, v, key, data in graph.edges(keys=True, data=True):
        edge_key = (u, v, key)
        if not _is_drivable(data):
            split.add_edge(u, v, key=key, **data)
            continue
        line = geometry_by_edge.get(edge_key)
        if line is None:
            split.add_edge(u, v, key=key, **data)
            continue
        events = event_at_edge.get(edge_key, [])
        if not events:
            split.add_edge(u, v, key=key, **data)
            continue
        length = float(data["length"])
        positions: list[tuple[float, Any]] = [(0.0, u)]
        for event in events:
            node = event["node_id"]
            if node not in split:
                split.add_node(
                    node,
                    x=event["x"],
                    y=event["y"],
                    virtual_snap_node=True,
                )
            if node != positions[-1][1] and event["measure"] > positions[-1][0]:
                positions.append((event["measure"], node))
        positions.append((line.length, v))
        for (start_measure, start_node), (end_measure, end_node) in zip(
            positions, positions[1:]
        ):
            if start_node == end_node or end_measure <= start_measure:
                continue
            segment_data = dict(data)
            segment_data["length"] = length * (
                (end_measure - start_measure) / line.length
            )
            segment_data["geometry"] = substring_line(line, start_measure, end_measure)
            split.add_edge(start_node, end_node, key=key, **segment_data)

    for snap in snaps:
        location_id = str(snap["location_id"])
        if snap["status"] == "snapped" and location_id not in snap_node_by_location:
            raise PrototypeInputError(f"Failed to create virtual snap node for {location_id}")
    return split, snap_node_by_location


def substring_line(line: LineString, start: float, end: float) -> LineString:
    """Extract a line segment by projected distance without adding dependencies."""
    coordinates = list(line.coords)
    if start <= 0 and end >= line.length:
        return line
    output = [line.interpolate(start).coords[0]]
    cumulative = 0.0
    for first, second in zip(coordinates, coordinates[1:]):
        segment_length = Point(first).distance(Point(second))
        next_cumulative = cumulative + segment_length
        if start < next_cumulative < end:
            output.append(second)
        cumulative = next_cumulative
    output.append(line.interpolate(end).coords[0])
    if len(output) < 2:
        raise PrototypeInputError("Unable to split an edge into a non-zero line segment")
    return LineString(output)


def _haversine(
    latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float
) -> float:
    lat_a, lat_b = math.radians(latitude_a), math.radians(latitude_b)
    delta_lat = lat_b - lat_a
    delta_lon = math.radians(longitude_b - longitude_a)
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(value)))


def _route_linestring(
    graph: nx.MultiDiGraph, path: Sequence[Any], graph_crs: Any
) -> LineString | None:
    if len(path) < 2:
        return None
    coordinates: list[tuple[float, float]] = []
    for u, v in zip(path, path[1:]):
        edge = min(
            graph.get_edge_data(u, v).values(),
            key=lambda data: float(data.get("length", math.inf)),
        )
        geometry = edge.get("geometry")
        if geometry is None:
            geometry = LineString(
                [
                    (float(graph.nodes[u]["x"]), float(graph.nodes[u]["y"])),
                    (float(graph.nodes[v]["x"]), float(graph.nodes[v]["y"])),
                ]
            )
        coords = list(geometry.coords)
        if Point(coords[0]).distance(Point(graph.nodes[u]["x"], graph.nodes[u]["y"])) > Point(
            coords[-1]
        ).distance(Point(graph.nodes[u]["x"], graph.nodes[u]["y"])):
            coords.reverse()
        if coordinates and Point(coordinates[-1]).distance(Point(coords[0])) < 0.01:
            coordinates.extend(coords[1:])
        else:
            coordinates.extend(coords)
    if len(coordinates) < 2:
        return None
    return LineString(coordinates)


def _run_routes(
    graph: nx.MultiDiGraph,
    facilities: Sequence[Mapping[str, Any]],
    demands: Sequence[Mapping[str, Any]],
    facility_snaps: Sequence[Mapping[str, Any]],
    origin_snaps: Sequence[Mapping[str, Any]],
    cost_cutoff_m: float,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    nx.MultiDiGraph,
    list[dict[str, Any]],
]:
    all_snaps = [*facility_snaps, *origin_snaps]
    _, geometry_by_edge = build_edge_index(graph)
    split_graph, snap_nodes = build_split_graph(graph, all_snaps, geometry_by_edge)
    facility_node_rows = [
        (facility, snap)
        for facility, snap in zip(facilities, facility_snaps)
        if snap["status"] == "snapped"
    ]
    origin_rows: list[dict[str, Any]] = []
    route_geometries: list[dict[str, Any]] = []
    for demand, snap in zip(demands, origin_snaps):
        zcta = str(demand["zcta5"])
        nearest_straight_facility = min(
            facilities,
            key=lambda row: (
                _haversine(
                    float(demand["latitude"]),
                    float(demand["longitude"]),
                    float(row["latitude"]),
                    float(row["longitude"]),
                ),
                str(row["facility_id"]),
            ),
        )
        nearest_straight_distance = _haversine(
            float(demand["latitude"]),
            float(demand["longitude"]),
            float(nearest_straight_facility["latitude"]),
            float(nearest_straight_facility["longitude"]),
        )
        record: dict[str, Any] = {
            "zcta5": zcta,
            "population_estimate": int(demand["population_estimate"]),
            "population_margin_of_error": int(demand["population_margin_of_error"]),
            "origin_snap_distance_m": float(snap["connector_distance_m"]),
            "origin_snap_status": snap["status"],
            "origin_snap_node_x": snap.get("snap_x"),
            "origin_snap_node_y": snap.get("snap_y"),
            "origin_snap_warning": snap.get("warning"),
            "network_status": "origin_snap_failed",
            "network_nearest_facility_id": None,
            "network_nearest_facility_location_type": None,
            "straight_line_nearest_facility_id": str(
                nearest_straight_facility["facility_id"]
            ),
            "straight_line_nearest_facility_location_type": nearest_straight_facility[
                "location_type"
            ],
            "straight_line_distance_to_nearest_facility_m": nearest_straight_distance,
            "facility_snap_distance_m": None,
            "facility_snap_status": None,
            "straight_line_distance_to_selected_facility_m": None,
            "network_path_distance_m": None,
            "snap_connector_distance_m": None,
            "network_distance_including_snap_connectors_m": None,
            "warning": snap.get("warning"),
        }
        if snap["status"] != "snapped":
            record["exclusion_reason"] = "origin_connector_exceeds_snap_threshold"
            origin_rows.append(record)
            continue
        origin_node = snap_nodes[zcta]
        distances, paths = nx.single_source_dijkstra(
            split_graph,
            origin_node,
            cutoff=cost_cutoff_m,
            weight="length",
        )
        candidates = []
        for facility, facility_snap in facility_node_rows:
            fid = str(facility["facility_id"])
            facility_node = snap_nodes[fid]
            if facility_node not in distances:
                continue
            candidates.append((float(distances[facility_node]), fid, facility))
        if not candidates:
            record["network_status"] = "unreachable_within_cost_cutoff"
            record["exclusion_reason"] = (
                "no_directed_route_to_any_snapped_facility_within_network_cost_cutoff"
            )
            origin_rows.append(record)
            continue
        route_cost, facility_id, facility = min(candidates, key=lambda row: (row[0], row[1]))
        facility_snap_record = next(
            snap_row for row, snap_row in zip(facilities, facility_snaps)
            if str(row["facility_id"]) == facility_id
        )
        straight_distance = _haversine(
            float(demand["latitude"]),
            float(demand["longitude"]),
            float(facility["latitude"]),
            float(facility["longitude"]),
        )
        connector_sum = float(snap["connector_distance_m"]) + float(
            facility_snap_record["connector_distance_m"]
        )
        record.update(
            {
                "network_status": "reachable",
                "network_nearest_facility_id": facility_id,
                "network_nearest_facility_location_type": facility["location_type"],
                "facility_snap_distance_m": float(
                    facility_snap_record["connector_distance_m"]
                ),
                "facility_snap_status": facility_snap_record["status"],
                "facility_snap_warning": facility_snap_record.get("warning"),
                "straight_line_distance_to_selected_facility_m": straight_distance,
                "network_path_distance_m": route_cost,
                "snap_connector_distance_m": connector_sum,
                "network_distance_including_snap_connectors_m": route_cost + connector_sum,
                "network_to_straight_line_ratio": (
                    (route_cost + connector_sum) / straight_distance
                    if straight_distance > 0
                    else None
                ),
                "warning": ";".join(
                    item
                    for item in (snap.get("warning"), facility_snap_record.get("warning"))
                    if item
                )
                or None,
                "connection_validation": (
                    "straight-line connectors are geometric approximations; barrier/driveway "
                    "traversability has not been verified"
                ),
            }
        )
        path = paths[snap_nodes[facility_id]]
        route_line = _route_linestring(split_graph, path, split_graph.graph.get("crs"))
        if route_line is not None:
            to_wgs84 = Transformer.from_crs(split_graph.graph["crs"], "EPSG:4326", always_xy=True)
            route_wgs84 = LineString(
                [to_wgs84.transform(x, y) for x, y, *_ in route_line.coords]
            )
            route_geometries.append(
                {
                    "type": "Feature",
                    "geometry": mapping(route_wgs84),
                    "properties": {
                        "feature_type": "selected_route",
                        "zcta5": zcta,
                        "facility_id": facility_id,
                        "facility_class": facility["location_type"],
                        "network_path_distance_m": route_cost,
                        "route_nodes": len(path),
                    },
                }
            )
        origin_rows.append(record)

    facility_audit = []
    for facility, snap in zip(facilities, facility_snaps):
        facility_audit.append(
            {
                "facility_id": str(facility["facility_id"]),
                "location_type": facility["location_type"],
                "longitude": float(facility["longitude"]),
                "latitude": float(facility["latitude"]),
                "connector_distance_m": float(snap["connector_distance_m"]),
                "snap_status": snap["status"],
                "snap_x": snap.get("snap_x"),
                "snap_y": snap.get("snap_y"),
                "warning": snap.get("warning"),
                "connection_validation": snap["connection_validation"],
            }
        )
    return origin_rows, facility_audit, split_graph, route_geometries


def _weighted_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    reachable = [row for row in rows if row["network_status"] == "reachable"]
    fields = {
        "network_path": "network_path_distance_m",
        "network_including_connectors": "network_distance_including_snap_connectors_m",
        "straight_line_same_destination": "straight_line_distance_to_selected_facility_m",
    }
    if not reachable:
        empty_distribution = {
            "n": 0,
            "population_weight_sum": 0,
            "unweighted": {
                name: None
                for name in ("minimum", "p25", "median", "p75", "maximum", "mean")
            },
            "population_weighted": {
                name: None
                for name in ("minimum", "p25", "median", "p75", "maximum", "mean")
            },
        }
        return {
            "n": 0,
            "reachable_population": 0,
            "unreachable_origin_count": len(rows),
            "origin_snap_failed_count": sum(
                row["origin_snap_status"] != "snapped" for row in rows
            ),
            **{
                name: empty_distribution
                for name in fields
            },
            "straight_line_to_nearest_facility_all_origins": (
                summarize_distribution(
                    [
                        float(row["straight_line_distance_to_nearest_facility_m"])
                        for row in rows
                    ],
                    [int(row["population_estimate"]) for row in rows],
                )
                if rows
                else None
            ),
            "population_weighted_network_to_straight_line_ratio": None,
        }
    weights = [int(row["population_estimate"]) for row in reachable]
    return {
        "n": len(reachable),
        "reachable_population": sum(weights),
        "unreachable_origin_count": sum(row["network_status"] != "reachable" for row in rows),
        "origin_snap_failed_count": sum(row["origin_snap_status"] != "snapped" for row in rows),
        **{
            name: summarize_distribution(
                [float(row[field]) for row in reachable], weights
            )
            for name, field in fields.items()
        },
        "straight_line_to_nearest_facility_all_origins": summarize_distribution(
            [
                float(row["straight_line_distance_to_nearest_facility_m"])
                for row in rows
            ],
            [int(row["population_estimate"]) for row in rows],
        ),
        "population_weighted_network_to_straight_line_ratio": (
            (
                sum(
                    float(row["network_distance_including_snap_connectors_m"])
                    * int(row["population_estimate"])
                    for row in reachable
                )
                / denominator
            )
            if (
                denominator := sum(
                    float(row["straight_line_distance_to_selected_facility_m"])
                    * int(row["population_estimate"])
                    for row in reachable
                )
            )
            else None
        ),
    }


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    if not rows:
        raise ValueError(f"Refusing to write empty CSV: {path}")
    fieldnames = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def _feature(geometry: Any, properties: Mapping[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "geometry": mapping(geometry), "properties": dict(properties)}


def _write_geojson(path: Path, features: Sequence[Mapping[str, Any]]) -> None:
    path.write_text(
        json.dumps(
            {"type": "FeatureCollection", "features": list(features)},
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Cannot serialize output value {type(value).__name__}")


def _create_diagnostics(
    output_dir: Path,
    geography: Mapping[str, Any],
    demands: Sequence[Mapping[str, Any]],
    facilities: Sequence[Mapping[str, Any]],
    origin_results: Sequence[Mapping[str, Any]],
    facility_audit: Sequence[Mapping[str, Any]],
    route_features: Sequence[Mapping[str, Any]],
    split_graph: nx.MultiDiGraph,
    graph: nx.MultiDiGraph,
    boundary_buffer_m: float,
) -> dict[str, Any]:
    local_doc = _load_json(
        repository_root() / "frontend" / "public" / "ohio-research" / "study_areas.geojson"
    )
    checks_by_id = {row["zcta5"]: row for row in geography["zcta_geometry_checks"]}
    boundary_features = []
    local_shapes = []
    for feature in local_doc["features"]:
        zcta = str(feature["properties"]["zcta5"])
        local_geom = shape(feature["geometry"])
        official_geom = geography["official_zcta_boundary_features"][zcta]
        boundary_features.append(
            _feature(
                local_geom,
                {
                    "feature_type": "local_study_zcta",
                    "zcta5": zcta,
                    "geometry_source": "existing AccessBridge study_areas.geojson",
                    "symmetric_difference_pct_of_official_area": checks_by_id[zcta][
                        "symmetric_difference_pct_of_official_area"
                    ],
                    "lucas_land_share_pct": checks_by_id[zcta]["lucas_land_share_pct"],
                },
            )
        )
        boundary_features.append(
            _feature(
                transform(
                    Transformer.from_crs("EPSG:4269", "EPSG:4326", always_xy=True).transform,
                    official_geom,
                ),
                {
                    "feature_type": "official_2020_zcta",
                    "zcta5": zcta,
                    "geometry_source": "U.S. Census Bureau 2020 TIGER/Line ZCTA",
                },
            )
        )
        local_shapes.append(local_geom)
    county_geometry = geography["official_lucas_county_geometry_native"]
    to_wgs84 = Transformer.from_crs(METRIC_CRS, "EPSG:4326", always_xy=True)
    study_metric = unary_union(
        [
            transform(
                Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True).transform,
                geom,
            )
            for geom in local_shapes
        ]
    )
    buffered = study_metric.buffer(boundary_buffer_m)
    graph_points = [Point(float(data["x"]), float(data["y"])) for _, data in graph.nodes(data=True)]
    graph_bounds = box(
        min(point.x for point in graph_points),
        min(point.y for point in graph_points),
        max(point.x for point in graph_points),
        max(point.y for point in graph_points),
    )
    cover_features = [
        _feature(
            transform(Transformer.from_crs(METRIC_CRS, "EPSG:4326", always_xy=True).transform, buffered),
            {
                "feature_type": "study_area_buffer",
                "buffer_distance_m": boundary_buffer_m,
                "basis": "existing generalized study ZCTA polygons",
            },
        ),
        _feature(
            transform(Transformer.from_crs(METRIC_CRS, "EPSG:4326", always_xy=True).transform, graph_bounds),
            {
                "feature_type": "archived_graph_node_extent",
                "node_count": graph.number_of_nodes(),
                "directed_edge_count": graph.number_of_edges(),
                "warning": "Node extent is a bounding box, not proof of complete road coverage.",
            },
        ),
        _feature(
            transform(
                Transformer.from_crs("EPSG:4269", "EPSG:4326", always_xy=True).transform,
                county_geometry,
            ),
            {
                "feature_type": "official_2020_lucas_county",
                "county_fips": COUNTY_FIPS,
            },
        ),
    ]
    snap_features: list[dict[str, Any]] = list(route_features)
    point_transformer = Transformer.from_crs(METRIC_CRS, "EPSG:4326", always_xy=True)
    origin_by_id = {str(row["zcta5"]): row for row in demands}
    result_by_id = {str(row["zcta5"]): row for row in origin_results}
    for zcta, demand in origin_by_id.items():
        result = result_by_id[zcta]
        snap_features.append(
            _feature(
                Point(float(demand["longitude"]), float(demand["latitude"])),
                {
                    "feature_type": "demand_internal_point",
                    "zcta5": zcta,
                    "population_estimate_complete_zcta": int(demand["population_estimate"]),
                    "network_status": result["network_status"],
                    "warning": result.get("warning"),
                },
            )
        )
        if result["origin_snap_status"] == "snapped":
            location = transform(
                point_transformer.transform,
                Point(result["origin_snap_node_x"], result["origin_snap_node_y"]),
            )
            snap_features.append(
                _feature(
                    location,
                    {
                        "feature_type": "origin_network_snap",
                        "zcta5": zcta,
                        "snap_distance_m": result["origin_snap_distance_m"],
                        "snap_status": result["origin_snap_status"],
                    },
                )
            )
            origin_metric = transform(
                Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True).transform,
                Point(float(demand["longitude"]), float(demand["latitude"])),
            )
            snap_features.append(
                _feature(
                    transform(
                        point_transformer.transform,
                        LineString(
                            [
                                (origin_metric.x, origin_metric.y),
                                (result["origin_snap_node_x"], result["origin_snap_node_y"]),
                            ]
                        ),
                    ),
                    {
                        "feature_type": "origin_connector",
                        "zcta5": zcta,
                        "distance_m": result["origin_snap_distance_m"],
                        "warning": result.get("warning"),
                        "validation": "straight-line geometry only; road access/barriers unverified",
                    },
                )
            )
    for facility, audit in zip(facilities, facility_audit):
        snap_features.append(
            _feature(
                Point(float(facility["longitude"]), float(facility["latitude"])),
                {
                    "feature_type": "hrsa_facility",
                    "facility_id": facility["facility_id"],
                    "facility_class": facility["location_type"],
                    "snap_status": audit["snap_status"],
                },
            )
        )
        if audit["snap_status"] == "snapped":
            point = transform(
                point_transformer.transform,
                Point(audit["snap_x"], audit["snap_y"]),
            )
            snap_features.append(
                _feature(
                    point,
                    {
                        "feature_type": "facility_network_snap",
                        "facility_id": facility["facility_id"],
                        "facility_class": facility["location_type"],
                        "snap_distance_m": audit["connector_distance_m"],
                    },
                )
            )
            facility_metric = transform(
                Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True).transform,
                Point(float(facility["longitude"]), float(facility["latitude"])),
            )
            snap_features.append(
                _feature(
                    transform(
                        point_transformer.transform,
                        LineString(
                            [(facility_metric.x, facility_metric.y), (audit["snap_x"], audit["snap_y"])]
                        ),
                    ),
                    {
                        "feature_type": "facility_connector",
                        "facility_id": facility["facility_id"],
                        "facility_class": facility["location_type"],
                        "distance_m": audit["connector_distance_m"],
                        "warning": audit.get("warning"),
                        "validation": "straight-line geometry only; driveway/barrier access unverified",
                    },
                )
            )
    _write_geojson(output_dir / "geography_comparison.geojson", boundary_features)
    _write_geojson(output_dir / "graph_coverage.geojson", cover_features)
    _write_geojson(output_dir / "snaps_connectors_and_routes.geojson", snap_features)
    graph_edge_features = []
    for u, v, key, data in graph.edges(keys=True, data=True):
        if not _is_drivable(data):
            continue
        edge = _edge_line(graph, u, v, data)
        graph_edge_features.append(
            _feature(
                transform(to_wgs84.transform, edge),
                {
                    "feature_type": "directed_drivable_network_edge",
                    "from_node": str(u),
                    "to_node": str(v),
                    "edge_key": str(key),
                    "length_m": float(data["length"]),
                    "highway": data.get("highway"),
                },
            )
        )
    _write_geojson(output_dir / "network_edges.geojson", graph_edge_features)
    _write_csv(output_dir / "geography_validation.csv", geography["zcta_geometry_checks"])

    fig, axis = plt.subplots(figsize=(11, 9), constrained_layout=True)
    local_gdf = gpd.GeoDataFrame(
        {"zcta5": list(local_doc["features"])},
        geometry=[shape(feature["geometry"]) for feature in local_doc["features"]],
        crs="EPSG:4326",
    ).to_crs(METRIC_CRS)
    official_records = [
        (zcta, geom)
        for zcta, geom in geography["official_zcta_boundary_features"].items()
    ]
    official_gdf = gpd.GeoDataFrame(
        {"zcta5": [row[0] for row in official_records]},
        geometry=[row[1] for row in official_records],
        crs="EPSG:4269",
    ).to_crs(METRIC_CRS)
    county_gdf = gpd.GeoDataFrame(
        geometry=[county_geometry], crs="EPSG:4269"
    ).to_crs(METRIC_CRS)
    county_gdf.boundary.plot(ax=axis, color="#1B1B1B", linewidth=1.1, label="Lucas County")
    official_gdf.boundary.plot(ax=axis, color="#0072B2", linewidth=0.8, label="2020 Census ZCTA")
    local_gdf.boundary.plot(ax=axis, color="#D55E00", linewidth=0.6, linestyle="--", label="Local study geometry")
    axis.set_title("Study ZCTA geometries compared with official Census boundaries")
    axis.set_xlabel("Easting (EPSG:26917, m)")
    axis.set_ylabel("Northing (EPSG:26917, m)")
    axis.set_aspect("equal", adjustable="datalim")
    axis.grid(color="#DDDDDD", linewidth=0.5)
    axis.legend(loc="best")
    fig.text(
        0.01,
        0.005,
        "Local study polygons are compared with official TIGER/Line ZCTAs; distances are projected meters.",
        fontsize=8,
    )
    fig.savefig(output_dir / "geography_boundary_comparison.png", dpi=180)
    plt.close(fig)

    fig, axis = plt.subplots(figsize=(11, 9), constrained_layout=True)
    official_gdf.boundary.plot(ax=axis, color="#BBBBBB", linewidth=0.6)
    edge_segments = []
    for _, _, _, data in graph.edges(keys=True, data=True):
        geom = data.get("geometry")
        if geom is not None and _is_drivable(data):
            edge_segments.append(list(geom.coords))
    axis.add_collection(
        LineCollection(edge_segments, colors="#888888", linewidths=0.16, alpha=0.55)
    )
    axis.autoscale_view()
    axis.scatter(
        [Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True).transform(
            row["longitude"], row["latitude"]
        )[0] for row in demands],
        [Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True).transform(
            row["longitude"], row["latitude"]
        )[1] for row in demands],
        marker="o",
        s=22,
        c="#E69F00",
        edgecolors="#222222",
        linewidths=0.3,
        label="ZCTA internal point",
        zorder=4,
    )
    axis.scatter(
        [Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True).transform(
            row["longitude"], row["latitude"]
        )[0] for row in facilities],
        [Transformer.from_crs("EPSG:4326", METRIC_CRS, always_xy=True).transform(
            row["longitude"], row["latitude"]
        )[1] for row in facilities],
        marker="^",
        s=18,
        c="#009E73",
        edgecolors="#222222",
        linewidths=0.25,
        label="HRSA facility",
        zorder=4,
    )
    axis.set_title("Archived directed drive graph, origins, and HRSA facility points")
    axis.set_xlabel("Easting (EPSG:26917, m)")
    axis.set_ylabel("Northing (EPSG:26917, m)")
    axis.set_aspect("equal", adjustable="datalim")
    axis.grid(color="#DDDDDD", linewidth=0.5)
    axis.legend(loc="best")
    fig.text(
        0.01,
        0.005,
        "Node and edge extent depicts the archived directed drive graph; it does not establish road-access validity.",
        fontsize=8,
    )
    fig.savefig(output_dir / "network_origins_facilities.png", dpi=180)
    plt.close(fig)

    fig, axis = plt.subplots(figsize=(8, 7), constrained_layout=True)
    reachable = [row for row in origin_results if row["network_status"] == "reachable"]
    straight = [row["straight_line_distance_to_selected_facility_m"] / 1000 for row in reachable]
    network = [row["network_distance_including_snap_connectors_m"] / 1000 for row in reachable]
    maximum = max(straight + network) * 1.05
    axis.scatter(straight, network, c="#0072B2", s=38, alpha=0.8, edgecolors="white")
    axis.plot([0, maximum], [0, maximum], color="#666666", linestyle="--", label="Equal distances")
    for row, x, y in zip(reachable, straight, network):
        if row["zcta5"] in {"43547", "43620", "43412"}:
            axis.annotate(row["zcta5"], (x, y), xytext=(5, 5), textcoords="offset points")
    axis.set_xlim(0, maximum)
    axis.set_ylim(0, maximum)
    axis.set_aspect("equal", adjustable="box")
    axis.set_xlabel("Straight-line distance to selected facility (km)")
    axis.set_ylabel("Network path + connectors (km)")
    axis.set_title("Baseline comparison at the same ZCTA origin and selected destination")
    axis.grid(color="#DDDDDD", linewidth=0.6)
    axis.legend()
    axis.text(
        0.02,
        0.02,
        "ZCTA-level ecological distances; not travel time or realized access.",
        transform=axis.transAxes,
        fontsize=8,
    )
    fig.text(
        0.01,
        0.005,
        "Network measure includes both snap connectors; the dashed line denotes equal distance.",
        fontsize=8,
    )
    fig.savefig(output_dir / "distance_comparison.png", dpi=180)
    plt.close(fig)
    return {
        "graph_node_count": graph.number_of_nodes(),
        "graph_directed_edge_count": graph.number_of_edges(),
        "graph_node_extent_projected_m": [
            min(point.x for point in graph_points),
            min(point.y for point in graph_points),
            max(point.x for point in graph_points),
            max(point.y for point in graph_points),
        ],
        "study_union_buffer_m": boundary_buffer_m,
        "graph_node_count_inside_buffered_study_extent": sum(
            buffered.covers(point) for point in graph_points
        ),
        "graph_node_count_outside_buffered_study_extent": sum(
            not buffered.covers(point) for point in graph_points
        ),
        "weak_component_count": nx.number_weakly_connected_components(split_graph),
        "route_features_written": len(route_features),
        "excluded_origin_count": sum(
            row["network_status"] != "reachable" for row in origin_results
        ),
    }


def _format_km(value: float | None) -> str:
    return "n/a" if value is None else f"{value / 1000:.3f}"


def _write_report(path: Path, document: Mapping[str, Any]) -> None:
    baseline = document["facility_scenarios"]["all_classes"]["summary"]
    geo = document["geographic_validation"]
    lines = [
        "# Lucas County healthcare network accessibility engine v2",
        "",
        f"- **Run ID:** `{document['run_id']}`",
        f"- **Execution UTC:** `{document['generated_utc']}`",
        f"- **Engine version:** `{document['engine_version']}`",
        f"- **Network graph ID:** `{document['network']['graph_id']}`",
        f"- **Origins:** {document['study_area']['zcta_count']} complete ZCTAs",
        f"- **ACS weight sum:** {document['study_area']['population_estimate_sum_complete_zctas']:,}",
        "",
        "> The ACS total is the sum of population estimates for 26 complete ZCTAs selected by largest land-area overlap; it is not the population residing within Lucas County. All distances are geographic distances, not travel times or measures of realized healthcare access.",
        "",
        "## Baseline distances",
        "",
        "| Measure | Population-weighted mean | Population-weighted median | P25 | P75 |",
        "|---|---:|---:|---:|---:|",
    ]
    for name in ("network_path", "network_including_connectors", "straight_line_same_destination"):
        stats = baseline[name]["population_weighted"]
        lines.append(
            f"| {name.replace('_', ' ')} (km) | {_format_km(stats['mean'])} | "
            f"{_format_km(stats['median'])} | {_format_km(stats['p25'])} | "
            f"{_format_km(stats['p75'])} |"
        )
    lines.extend(
        [
            "",
            "Network path distance is measured only between points snapped onto the directed road graph. The origin and facility connector distances are reported separately and are added only for the connector-inclusive distance. Connector segments are straight-line approximations; neither driveway access nor barrier crossing has been verified.",
            "",
            "## Geographic validation",
            "",
            f"- Gazetteer points matched all 26 demand coordinates: **{geo['summary']['all_26_gazetteer_points_match_and_are_in_local_polygons']}**.",
            f"- Gazetteer points fell inside the official Lucas County boundary: **{geo['summary']['all_26_points_inside_official_lucas_county']}**.",
            f"- Largest-overlap county assignment matched all 26 selected ZCTAs: **{geo['summary']['largest_overlap_assignment_matches_all_26']}**.",
            f"- ZCTAs crossing county boundaries: **{document['study_area']['zctas_crossing_county_boundaries']}**; complete-ZCTA ACS weight sum in these ZCTAs: **{document['study_area']['complete_zcta_population_in_cross_boundary_zctas']:,}** (not an estimate of out-of-county residents).",
            f"- Maximum local-versus-official boundary symmetric difference: **{geo['summary']['maximum_local_official_symmetric_difference_pct']:.2f}%** of official polygon area.",
            "",
            "The local study polygons are generalized and can differ materially from official 2020 Census geometry. The graph remains the archived graph built from the existing study polygons; this run does not replace or rebuild it.",
            "",
            "## Facility-class and snap sensitivity",
            "",
            "| Scenario | Eligible facilities P/S/M | Snapped / failed facilities | Reachable origins / population | Weighted path (km; change vs all-class) | Network + connectors (km; change) | Straight line (km; change) |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for scenario_name, scenario in document["facility_scenarios"].items():
        summary = scenario["summary"]
        counts = scenario["eligible_facility_counts_by_type"]
        comparison = next(
            row for row in document["facility_scenario_comparison"]
            if row["scenario"] == scenario_name
        )
        lines.append(
            f"| {scenario['label']} | {counts.get('Permanent', 0)} / "
            f"{counts.get('Seasonal', 0)} / {counts.get('Mobile', 0)} | "
            f"{summary['facility_snap_succeeded_count']} / {summary['facility_snap_failed_count']} | "
            f"{summary['reachable_origin_count']} / {summary['reachable_population_estimate']:,} | "
            f"{_format_km(comparison['population_weighted_network_path_distance_m'])} "
            f"({_format_km(comparison['change_vs_all_class_baseline_network_path_m'])}) | "
            f"{_format_km(comparison['population_weighted_network_including_connectors_m'])} "
            f"({_format_km(comparison['change_vs_all_class_baseline_network_including_connectors_m'])}) | "
            f"{_format_km(comparison['population_weighted_straight_line_m'])} "
            f"({_format_km(comparison['change_vs_all_class_baseline_straight_line_m'])}) |"
        )
    lines.extend(
        [
            "",
            "| Scenario | Origin limit | Facility limit | Origins snapped / failed | Facilities snapped / failed | Reachable origins | Reachable ACS weight (% of all) | Weighted path (km) | Weighted connector-inclusive (km) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    total_population = document["study_area"]["population_estimate_sum_complete_zctas"]
    for scenario_name, threshold in document["snap_threshold_scenarios"].items():
        summary = threshold["summary"]
        lines.append(
            f"| {scenario_name} | {threshold['origin_snap_limit_m']} m | "
            f"{threshold['facility_snap_limit_m']} m | "
            f"{summary['origin_snap_succeeded_count']} / {summary['origin_snap_failed_count']} | "
            f"{summary['facility_snap_succeeded_count']} / {summary['facility_snap_failed_count']} | "
            f"{summary['reachable_origin_count']} | {summary['reachable_population_estimate']:,} "
            f"({100 * summary['reachable_population_estimate'] / total_population:.1f}%) | "
            f"{_format_km(summary['network_path']['population_weighted']['mean'])} | "
            f"{_format_km(summary['network_including_connectors']['population_weighted']['mean'])} |"
        )
    lines.extend(
        [
            "",
            "A lower mean under a stricter snap threshold is not an improvement if difficult-to-snap origins and their population weights are excluded.",
            "",
            "## Geographic and routing exceptions",
            "",
            "| ZCTA | Finding |",
            "|---|---|",
        ]
    )
    for zcta, finding in document["exception_notes"].items():
        lines.append(f"| {zcta} | {finding} |")
    lines.extend(
        [
            "",
            "## Interpretation limits",
            "",
            "The engine does not model travel time, speeds, service availability, appointment access, eligibility, affordability, facility capacity, utilization, or causality. Census ACS population estimates are complete-ZCTA totals with uncertainty not propagated. Nearest-edge snapping improves geometric attachment compared with nearest nodes, but straight connectors remain unverified. Network coverage validation checks stored graph extents and route connectivity; it cannot establish complete OSM road tagging or source completeness. No 2SFCA/E2SFCA is calculated.",
            "",
            "## Diagnostic files",
            "",
            "- `geography_comparison.geojson`: local and official 2020 ZCTA geometry overlays.",
            "- `graph_coverage.geojson`: study polygon buffer, official county, and archived graph extent.",
            "- `snaps_connectors_and_routes.geojson`: origins, facilities, edge snaps, connectors, and selected baseline routes.",
            "- `zcta_distance_results.csv`: per-ZCTA distances and status by facility and threshold scenario.",
            "- `geography_validation.csv`: per-ZCTA Gazetteer, county-overlap, and geometry comparison checks.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def run_engine_v2(
    input_dir: Path | None = None,
    network_dir: Path | None = None,
    output_root: Path | None = None,
    geography_dir: Path = GEOGRAPHY_DIR,
) -> tuple[dict[str, Any], Path]:
    """Run the separately versioned edge-snapping engine from archived inputs."""
    input_dir = input_dir or default_input_dir()
    network_dir = network_dir or default_network_dir()
    output_root = output_root or ENGINE_OUTPUT_ROOT
    facilities, hrsa_provenance, demands, acs_provenance = load_analysis_inputs(
        input_dir=input_dir
    )
    graph, network_manifest, network_manifest_sha256 = load_network_archive(network_dir)
    geography_manifest = validate_geography_archive(geography_dir)
    geography = validate_study_geography(demands, geography_manifest, geography_dir)
    edge_frame, geometry_by_edge = build_edge_index(graph)

    input_checksums = {
        "hrsa_source": hrsa_provenance["sha256"],
        "acs_source": acs_provenance["sha256"],
        "demand_locations": acs_provenance["demand_locations_sha256"],
        "local_study_geometry": sha256_file(
            repository_root() / "frontend" / "public" / "ohio-research" / "study_areas.geojson"
        ),
        "network_manifest": network_manifest_sha256,
        **{
            f"network_graph:{name}": detail["sha256"]
            for name, detail in network_manifest["files"].items()
        },
        **{
            f"geography:{name}": detail["sha256"]
            for name, detail in geography_manifest["sources"].items()
        },
        "analysis_code": sha256_file(Path(__file__).parents[1] / "analysis.py"),
        "engine_code": sha256_file(Path(__file__)),
        "dependency_lock": sha256_file(prototype_root() / "uv.lock"),
    }
    settings = {
        "engine_version": ENGINE_VERSION,
        "origin_snap_thresholds_m": SNAP_THRESHOLDS_M,
        "facility_snap_threshold_m": BASELINE_SNAP_SETTINGS["facility_snap_distance_limit_m"],
        "connector_warning_threshold_m": CONNECTOR_WARNING_M,
        "graph_diagnostic_connector_limit_m": CONNECTOR_LIMIT_M,
        "network_cost_cutoff_m": NETWORK_COST_CUTOFF_M,
        "network_edge_filter": sorted(ROAD_EXCLUSIONS),
        "eligible_highway_classes": sorted(DRIVABLE_HIGHWAYS),
        "distance_unit": "meters",
        "snapping_method": "nearest eligible directed edge; virtual graph node inserted at projected edge position",
        "population_source": "2023 ACS 5-year B01003 total-population estimate for complete selected ZCTAs",
    }
    run_id = engine_run_identifier(settings, input_checksums)
    output_root = Path(output_root)
    output_dir = output_root / run_id
    if output_dir.exists():
        raise FileExistsError(f"Refusing to overwrite engine v2 outputs: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=False)

    facility_results: dict[str, Any] = {}
    facility_summaries: list[dict[str, Any]] = []
    baseline_result: dict[str, Any] | None = None
    baseline_facility_audit: list[dict[str, Any]] = []
    baseline_routes: list[dict[str, Any]] = []
    baseline_graph: nx.MultiDiGraph | None = None
    all_zcta_rows: list[dict[str, Any]] = []
    threshold_results: dict[str, Any] = {}

    def run_scenario(
        selected_facilities: Sequence[Mapping[str, Any]],
        origin_limit: float,
        facility_limit: float,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], nx.MultiDiGraph, list[dict[str, Any]]]:
        origin_snaps = snap_to_edges(
            demands, graph, edge_frame, geometry_by_edge, origin_limit
        )
        facility_snaps = snap_to_edges(
            selected_facilities, graph, edge_frame, geometry_by_edge, facility_limit
        )
        origin_rows, facility_audit, split_graph, route_features = _run_routes(
            graph,
            selected_facilities,
            demands,
            facility_snaps,
            origin_snaps,
            NETWORK_COST_CUTOFF_M,
        )
        return origin_rows, facility_audit, split_graph, route_features

    for scenario_name, details in FACILITY_SCENARIOS.items():
        included = [
            dict(facility)
            for facility in facilities
            if facility["location_type"] in details["included_location_types"]
        ]
        if len({facility["facility_id"] for facility in included}) != len(included):
            raise PrototypeInputError("Facility scenario has duplicate BPHC identifiers")
        origin_rows, facility_audit, split_graph, routes = run_scenario(
            included,
            BASELINE_SNAP_SETTINGS["origin_snap_distance_limit_m"],
            BASELINE_SNAP_SETTINGS["facility_snap_distance_limit_m"],
        )
        summary = _summary_with_facility(origin_rows, facility_audit, demands, len(included))
        scenario_doc = {
            "label": details["label"],
            "eligible_facility_count": len(included),
            "eligible_facility_counts_by_type": dict(
                Counter(facility["location_type"] for facility in included)
            ),
            "summary": summary,
            "origin_results": origin_rows,
            "facility_snap_audit": facility_audit,
        }
        facility_results[scenario_name] = scenario_doc
        for row in origin_rows:
            all_zcta_rows.append(
                {
                    "scenario_type": "facility_class",
                    "scenario": scenario_name,
                    **row,
                    "absolute_difference_m": (
                        abs(
                            row["network_distance_including_snap_connectors_m"]
                            - row["straight_line_distance_to_selected_facility_m"]
                        )
                        if row["network_status"] == "reachable"
                        else None
                    ),
                    "difference_network_minus_straight_line_m": (
                        row["network_distance_including_snap_connectors_m"]
                        - row["straight_line_distance_to_selected_facility_m"]
                        if row["network_status"] == "reachable"
                        else None
                    ),
                    "network_to_straight_line_ratio": (
                        row["network_distance_including_snap_connectors_m"]
                        / row["straight_line_distance_to_selected_facility_m"]
                        if row["network_status"] == "reachable"
                        and row["straight_line_distance_to_selected_facility_m"] > 0
                        else None
                    ),
                }
            )
        facility_summaries.append(
            {
                "scenario": scenario_name,
                "label": details["label"],
                "eligible_facilities": len(included),
                "permanent_facilities": sum(
                    facility["location_type"] == "Permanent" for facility in included
                ),
                "seasonal_facilities": sum(
                    facility["location_type"] == "Seasonal" for facility in included
                ),
                "mobile_facilities": sum(
                    facility["location_type"] == "Mobile" for facility in included
                ),
                "snapped_facilities": summary["facility_snap_succeeded_count"],
                "excluded_facilities": summary["facility_snap_failed_count"],
                "reachable_origins": summary["reachable_origin_count"],
                "reachable_population_estimate": summary["reachable_population_estimate"],
                "population_weighted_network_path_distance_m": summary[
                    "network_path"
                ]["population_weighted"]["mean"],
                "population_weighted_network_including_connectors_m": summary[
                    "network_including_connectors"
                ]["population_weighted"]["mean"],
                "population_weighted_straight_line_m": summary[
                    "straight_line_same_destination"
                ]["population_weighted"]["mean"],
            }
        )
        if scenario_name == "all_classes":
            baseline_result = scenario_doc
            baseline_facility_audit = facility_audit
            baseline_routes = routes
            baseline_graph = split_graph

    baseline_facilities = [
        dict(facility)
        for facility in facilities
        if facility["location_type"] in FACILITY_SCENARIOS["all_classes"]["included_location_types"]
    ]
    for origin_limit in SNAP_THRESHOLDS_M:
        origin_rows, facility_audit, _, _ = run_scenario(
            baseline_facilities,
            origin_limit,
            BASELINE_SNAP_SETTINGS["facility_snap_distance_limit_m"],
        )
        summary = _summary_with_facility(
            origin_rows,
            facility_audit,
            demands,
            len(baseline_facilities),
        )
        name = f"origin_{origin_limit}m_facility_fixed_500m"
        threshold_results[name] = {
            "origin_snap_limit_m": origin_limit,
            "facility_snap_limit_m": 500,
            "summary": summary,
        }
        for row in origin_rows:
            all_zcta_rows.append(
                {
                    "scenario_type": "snap_threshold",
                    "scenario": name,
                    **row,
                    "absolute_difference_m": (
                        abs(
                            row["network_distance_including_snap_connectors_m"]
                            - row["straight_line_distance_to_selected_facility_m"]
                        )
                        if row["network_status"] == "reachable"
                        else None
                    ),
                    "difference_network_minus_straight_line_m": (
                        row["network_distance_including_snap_connectors_m"]
                        - row["straight_line_distance_to_selected_facility_m"]
                        if row["network_status"] == "reachable"
                        else None
                    ),
                    "network_to_straight_line_ratio": (
                        row["network_distance_including_snap_connectors_m"]
                        / row["straight_line_distance_to_selected_facility_m"]
                        if row["network_status"] == "reachable"
                        and row["straight_line_distance_to_selected_facility_m"] > 0
                        else None
                    ),
                }
            )

    for facility_limit in SNAP_THRESHOLDS_M:
        origin_rows, facility_audit, _, _ = run_scenario(
            baseline_facilities,
            BASELINE_SNAP_SETTINGS["origin_snap_distance_limit_m"],
            facility_limit,
        )
        summary = _summary_with_facility(
            origin_rows,
            facility_audit,
            demands,
            len(baseline_facilities),
        )
        name = f"facility_{facility_limit}m_origin_fixed_1000m"
        threshold_results[name] = {
            "origin_snap_limit_m": 1000,
            "facility_snap_limit_m": facility_limit,
            "summary": summary,
        }
        for row in origin_rows:
            all_zcta_rows.append(
                {
                    "scenario_type": "snap_threshold",
                    "scenario": name,
                    **row,
                    "absolute_difference_m": (
                        abs(
                            row["network_distance_including_snap_connectors_m"]
                            - row["straight_line_distance_to_selected_facility_m"]
                        )
                        if row["network_status"] == "reachable"
                        else None
                    ),
                    "difference_network_minus_straight_line_m": (
                        row["network_distance_including_snap_connectors_m"]
                        - row["straight_line_distance_to_selected_facility_m"]
                        if row["network_status"] == "reachable"
                        else None
                    ),
                    "network_to_straight_line_ratio": (
                        row["network_distance_including_snap_connectors_m"]
                        / row["straight_line_distance_to_selected_facility_m"]
                        if row["network_status"] == "reachable"
                        and row["straight_line_distance_to_selected_facility_m"] > 0
                        else None
                    ),
                }
            )

    if baseline_result is None or baseline_graph is None:
        raise RuntimeError("Baseline facility scenario was not executed")
    baseline_summary = facility_results["all_classes"]["summary"]
    baseline_values = {
        "network_path": baseline_summary["network_path"]["population_weighted"]["mean"],
        "network_including_connectors": baseline_summary[
            "network_including_connectors"
        ]["population_weighted"]["mean"],
        "straight_line_same_destination": baseline_summary[
            "straight_line_same_destination"
        ]["population_weighted"]["mean"],
    }
    for row in facility_summaries:
        scenario_summary = facility_results[row["scenario"]]["summary"]
        row["change_vs_all_class_baseline_network_path_m"] = (
            scenario_summary["network_path"]["population_weighted"]["mean"]
            - baseline_values["network_path"]
            if scenario_summary["network_path"]["population_weighted"]["mean"] is not None
            and baseline_values["network_path"] is not None
            else None
        )
        row["change_vs_all_class_baseline_network_including_connectors_m"] = (
            scenario_summary["network_including_connectors"]["population_weighted"]["mean"]
            - baseline_values["network_including_connectors"]
            if scenario_summary["network_including_connectors"]["population_weighted"]["mean"]
            is not None
            and baseline_values["network_including_connectors"] is not None
            else None
        )
        row["change_vs_all_class_baseline_straight_line_m"] = (
            scenario_summary["straight_line_same_destination"]["population_weighted"]["mean"]
            - baseline_values["straight_line_same_destination"]
            if scenario_summary["straight_line_same_destination"]["population_weighted"]["mean"]
            is not None
            and baseline_values["straight_line_same_destination"] is not None
            else None
        )
    baseline_rows = baseline_result["origin_results"]
    exception_notes = _exception_notes(
        baseline_rows,
        geography["zcta_geometry_checks"],
        baseline_facility_audit,
    )
    geo_summary = {
        key: value
        for key, value in geography.items()
        if key not in {
            "official_zcta_boundary_features",
            "official_lucas_county_geometry",
            "official_lucas_county_geometry_native",
        }
    }
    geo_summary["source_manifest"] = dict(geography_manifest)
    document: dict[str, Any] = {
        "schema_version": 2,
        "engine_version": ENGINE_VERSION,
        "run_id": run_id,
        "generated_utc": _utc_now(),
        "study_area": geography["study_area"],
        "settings": settings,
        "software": {
            "python": platform.python_version(),
            "geopandas": gpd.__version__,
            "networkx": nx.__version__,
            "shapely": __import__("shapely").__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "matplotlib": matplotlib.__version__,
            "accessx": "0.1.1 (pinned upstream MIT dependency; graph loading only)",
            "accessx_commit": network_manifest["software"]["accessx_upstream_commit"],
        },
        "input_provenance": {
            "checksums": input_checksums,
            "hrsa": hrsa_provenance,
            "acs": acs_provenance,
        },
        "network": {
            "graph_version": network_manifest["graph_version"],
            "graph_id": network_manifest["graph_id"],
            "graph_manifest_sha256": network_manifest_sha256,
            "source": network_manifest["source"],
            "build_settings": network_manifest["build_settings"],
            "software": network_manifest["software"],
            "files": network_manifest["files"],
            "attribution": (
                "© OpenStreetMap contributors; ODbL 1.0. Graph loaded from archived local "
                "AccessX output. No live OSM request was made."
            ),
            "routing_implementation": (
                "AccessX is used to load the archived graph. Engine v2 uses its own typed "
                "nearest-edge snapping and NetworkX directed shortest paths."
            ),
        },
        "geographic_validation": geo_summary,
        "graph_diagnostics": _graph_diagnostics(
            graph,
            demands,
            baseline_facilities,
            boundary_buffer_m=3000,
        ),
        "facility_scenarios": facility_results,
        "facility_scenario_comparison": facility_summaries,
        "snap_threshold_scenarios": threshold_results,
        "exception_notes": exception_notes,
        "data_use_notice": (
            "Distance-to-facility measures describe geographic proximity only. They are not "
            "travel-time, realized-access, utilization, capacity, availability, affordability, "
            "or causal estimates."
        ),
    }
    canonical_json_bytes(_jsonable(document))
    _write_csv(output_dir / "facility_scenario_comparison.csv", facility_summaries)
    _write_csv(
        output_dir / "snap_threshold_comparison.csv",
        [
            {
                "scenario": name,
                "origin_snap_limit_m": scenario["origin_snap_limit_m"],
                "facility_snap_limit_m": scenario["facility_snap_limit_m"],
                "origin_snap_succeeded_count": scenario["summary"][
                    "origin_snap_succeeded_count"
                ],
                "origin_snap_failed_count": scenario["summary"]["origin_snap_failed_count"],
                "facility_snap_succeeded_count": scenario["summary"][
                    "facility_snap_succeeded_count"
                ],
                "facility_snap_failed_count": scenario["summary"][
                    "facility_snap_failed_count"
                ],
                "reachable_origin_count": scenario["summary"]["reachable_origin_count"],
                "reachable_population_estimate": scenario["summary"][
                    "reachable_population_estimate"
                ],
                "total_population_estimate_complete_zctas": scenario["summary"][
                    "total_population_estimate_complete_zctas"
                ],
                "population_weighted_network_path_distance_m": scenario["summary"][
                    "network_path"
                ]["population_weighted"]["mean"],
                "population_weighted_network_including_connectors_m": scenario[
                    "summary"
                ]["network_including_connectors"]["population_weighted"]["mean"],
                "population_weighted_straight_line_same_destination_m": scenario[
                    "summary"
                ]["straight_line_same_destination"]["population_weighted"]["mean"],
            }
            for name, scenario in threshold_results.items()
        ],
    )
    _write_csv(output_dir / "zcta_distance_results.csv", all_zcta_rows)
    diagnostics = _create_diagnostics(
        output_dir,
        geography,
        demands,
        baseline_facilities,
        baseline_rows,
        baseline_facility_audit,
        baseline_routes,
        baseline_graph,
        graph,
        3000,
    )
    document["diagnostic_outputs"] = diagnostics
    _write_report(output_dir / "engine_report.md", document)
    (output_dir / "engine_results.json").write_text(
        json.dumps(_jsonable(document), indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    outputs = {
        path.name: {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
        for path in sorted(output_dir.iterdir())
        if path.is_file()
    }
    provenance = {
        "schema_version": 1,
        "run_id": run_id,
        "generated_utc": document["generated_utc"],
        "input_checksums": input_checksums,
        "output_checksums": outputs,
        "accessx_license": "MIT; dependency pinned to reviewed upstream commit",
        "osm_license": "Open Database License (ODbL) 1.0; © OpenStreetMap contributors",
    }
    (output_dir / "provenance_manifest.json").write_text(
        json.dumps(provenance, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return document, output_dir


def _summary_with_facility(
    rows: Sequence[Mapping[str, Any]],
    facility_audit: Sequence[Mapping[str, Any]],
    demands: Sequence[Mapping[str, Any]],
    facility_count: int,
) -> dict[str, Any]:
    reachable = [row for row in rows if row["network_status"] == "reachable"]
    total_population = sum(int(row["population_estimate"]) for row in demands)
    reachable_population = sum(int(row["population_estimate"]) for row in reachable)
    summary = _weighted_summary(rows)
    summary.update(
        {
            "origin_count": len(rows),
            "reachable_origin_count": len(reachable),
            "origin_snap_succeeded_count": sum(
                row["origin_snap_status"] == "snapped" for row in rows
            ),
            "origin_snap_failed_count": sum(
                row["origin_snap_status"] != "snapped" for row in rows
            ),
            "unreachable_within_cost_cutoff_count": sum(
                row["network_status"] == "unreachable_within_cost_cutoff" for row in rows
            ),
            "facility_count": facility_count,
            "facility_snap_succeeded_count": sum(
                row["snap_status"] == "snapped" for row in facility_audit
            ),
            "facility_snap_failed_count": sum(
                row["snap_status"] != "snapped" for row in facility_audit
            ),
            "total_population_estimate_complete_zctas": total_population,
            "reachable_population_estimate": reachable_population,
            "population_reachability_pct_complete_zcta_weights": (
                100 * reachable_population / total_population if total_population else None
            ),
        }
    )
    return summary


def _exception_notes(
    rows: Sequence[Mapping[str, Any]],
    geometry_rows: Sequence[Mapping[str, Any]],
    facility_audit: Sequence[Mapping[str, Any]],
) -> dict[str, str]:
    by_zcta = {str(row["zcta5"]): row for row in rows}
    geo_by_zcta = {str(row["zcta5"]): row for row in geometry_rows}
    notes: dict[str, str] = {}
    if "43547" in by_zcta:
        row = by_zcta["43547"]
        geom = geo_by_zcta["43547"]
        notes["43547"] = (
            f"Absolute network-minus-straight-line difference is "
            f"{(row['network_distance_including_snap_connectors_m'] - row['straight_line_distance_to_selected_facility_m'])/1000:.3f} km; "
            f"origin connector is {row['origin_snap_distance_m']:.1f} m. Separately, local polygon area is "
            f"{geom['local_to_official_area_ratio']:.3f} of official and symmetric difference is "
            f"{geom['symmetric_difference_pct_of_official_area']:.1f}%. The boundary mismatch does not itself explain the route difference."
        )
    if "43620" in by_zcta:
        row = by_zcta["43620"]
        same = (
            row["origin_snap_node_x"] == next(
                (
                    audit["snap_x"]
                    for audit in facility_audit
                    if audit["facility_id"] == row["network_nearest_facility_id"]
                ),
                None,
            )
            and row["origin_snap_node_y"] == next(
                (
                    audit["snap_y"]
                    for audit in facility_audit
                    if audit["facility_id"] == row["network_nearest_facility_id"]
                ),
                None,
            )
        )
        notes["43620"] = (
            f"Straight-line denominator is {row['straight_line_distance_to_selected_facility_m']:.2f} m; "
            f"both points snap to the same edge location: {same}. The ratio is explicitly unstable and is not an interpretable standalone accessibility finding."
        )
    if "43412" in by_zcta:
        row = by_zcta["43412"]
        notes["43412"] = (
            f"Origin connector is {row['origin_snap_distance_m']:.1f} m and facility connector is "
            f"{row['facility_snap_distance_m']:.1f} m; together {row['snap_connector_distance_m']:.1f} m. "
            "Road edge proximity is computed, but traversability of either straight connector to an entrance or through barriers is unverified."
        )
    return notes


def _graph_diagnostics(
    graph: nx.MultiDiGraph,
    demands: Sequence[Mapping[str, Any]],
    facilities: Sequence[Mapping[str, Any]],
    boundary_buffer_m: float,
) -> dict[str, Any]:
    index, geometries = build_edge_index(graph)
    origin_snaps = snap_to_edges(
        demands, graph, index, geometries, CONNECTOR_LIMIT_M, CONNECTOR_WARNING_M
    )
    facility_snaps = snap_to_edges(
        facilities, graph, index, geometries, CONNECTOR_LIMIT_M, CONNECTOR_WARNING_M
    )
    return {
        "graph_nodes": graph.number_of_nodes(),
        "graph_directed_edges": graph.number_of_edges(),
        "eligible_drivable_edges": len(index),
        "weak_component_count": nx.number_weakly_connected_components(graph),
        "all_origins_snapped_within_1km": sum(
            row["status"] == "snapped" for row in origin_snaps
        ),
        "all_facilities_snapped_within_1km": sum(
            row["status"] == "snapped" for row in facility_snaps
        ),
        "origin_edge_connector_range_m": [
            min(row["connector_distance_m"] for row in origin_snaps),
            max(row["connector_distance_m"] for row in origin_snaps),
        ],
        "facility_edge_connector_range_m": [
            min(row["connector_distance_m"] for row in facility_snaps),
            max(row["connector_distance_m"] for row in facility_snaps),
        ],
        "study_buffer_m": boundary_buffer_m,
        "coverage_warning": (
            "Stored graph extent and routes are checked, but OSM source completeness, "
            "barriers, private access, and entrance connectivity cannot be established."
        ),
    }
