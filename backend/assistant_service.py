Warning: truncated output (original token count: 18332)
Total output lines: 1336

from __future__ import annotations

import csv
import hashlib
import json
import logging
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from . import gemini_provider

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)

METRICS_PATH = ROOT / "frontend" / "public" / "ohio-research" / "metrics.json"
MANIFEST_PATH = ROOT / "frontend" / "public" / "ohio-research" / "manifest.json"
ENGINE_V2_PATH = ROOT / "frontend" / "public" / "research-engine-v2" / "data.json"
ENGINE_V3_PATH = ROOT / "frontend" / "public" / "research-engine-v3" / "data.json"
_facility_input_dir = Path(os.getenv(
    "ACCESSBRIDGE_HRSA_INPUT_DIR",
    "research/network_accessibility_prototype/inputs/lucas_county",
))
FACILITY_INPUT_DIR = _facility_input_dir if _facility_input_dir.is_absolute() else ROOT / _facility_input_dir
FACILITY_MANIFEST_NAME = os.getenv("ACCESSBRIDGE_HRSA_MANIFEST", "hrsa_source_manifest.json")
_LOGGER = logging.getLogger(__name__)

DOCUMENT_SOURCES = (
    "docs/methodology.md",
    "docs/validation.md",
    "README.md",
    "research/network_accessibility_prototype/README.md",
    "frontend/public/research-engine-v2/engine_report.md",
    "frontend/public/research-engine-v3/advanced_report.md",
)


def retrieve_documentation(query: str, root: Path = ROOT, limit: int = 5) -> list[dict[str, Any]]:
    """Return deterministic, source-addressable documentation excerpts relevant to a query."""
    terms = {term for term in re.findall(r"[a-z0-9]{3,}", query.lower()) if term not in {"the", "and", "for", "with", "from", "what", "which", "does", "how", "why", "area", "zcta"}}
    if not terms:
        return []
    matches: list[tuple[int, str, str]] = []
    for relative in DOCUMENT_SOURCES:
        path = root / relative
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            continue
        for index, line in enumerate(lines):
            if not line.strip():
                continue
            normalized = line.lower()
            score = sum(normalized.count(term) for term in terms)
            if score:
                excerpt = " ".join(item.strip() for item in lines[max(0, index - 1):min(len(lines), index + 2)] if item.strip())
                matches.append((score, relative, excerpt[:1200]))
    matches.sort(key=lambda item: (-item[0], item[1], item[2]))
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for score, relative, excerpt in matches:
        key = (relative, excerpt)
        if key in seen:
            continue
        seen.add(key)
        results.append({"source": relative, "excerpt": excerpt, "relevance": score})
        if len(results) >= limit:
            break
    return results

INDICATORS: dict[str, dict[str, str]] = {
    "diabetes_pct": {"label": "Diabetes prevalence estimate", "units": "% of adults"},
    "high_blood_pressure_pct": {"label": "High blood pressure prevalence estimate", "units": "% of adults"},
    "depression_pct": {"label": "Depression prevalence estimate", "units": "% of adults"},
    "foodinsecu_pct": {"label": "Adult food insecurity", "units": "% of adults"},
    "median_household_income_usd": {"label": "Median household income", "units": "2023 inflation-adjusted USD"},
    "poverty_rate_pct": {"label": "Population below poverty level", "units": "% of poverty universe"},
    "no_vehicle_household_rate_pct": {"label": "Occupied households with no vehicle", "units": "% of occupied households"},
    "insured_population_count": {"label": "Insured population", "units": "ACS estimate"},
    "uninsured_population_count": {"label": "Uninsured population", "units": "ACS estimate"},
    "insured_population_pct": {"label": "Insured population", "units": "% of civilian noninstitutionalized population"},
    "uninsured_population_pct": {"label": "Uninsured population", "units": "% of civilian noninstitutionalized population"},
    "nearest_hrsa_center_km": {"label": "Distance to nearest HRSA center", "units": "straight-line km"},
    "health_need_score": {"label": "Health-need percentile score", "units": "within-study percentile, 0-100"},
    "social_disadvantage_score": {"label": "Social-disadvantage percentile score", "units": "within-study percentile, 0-100"},
    "healthcare_access_barrier_score": {"label": "HRSA-distance percentile score", "units": "within-study percentile, 0-100"},
    "exploratory_composite_score": {"label": "Exploratory composite score", "units": "within-study score, 0-100"},
}

RANKABLE_INDICATORS = {
    "foodinsecu_pct",
    "poverty_rate_pct",
    "no_vehicle_household_rate_pct",
    "nearest_hrsa_center_km",
    "social_disadvantage_score",
    "healthcare_access_barrier_score",
    "exploratory_composite_score",
    "network_nearest_path_distance_m",
    "facility_opportunities_within_5km",
    "facility_opportunities_within_10km",
    "hansen_count_potential_5km",
}

_CITATIONS = {
    "metrics": {
        "label": "Published Lucas County indicator bundle",
        "path": "frontend/public/ohio-research/metrics.json",
    },
    "manifest": {
        "label": "Lucas County data provenance and methodology manifest",
        "path": "frontend/public/ohio-research/manifest.json",
    },
    "engine_v2": {
        "label": "AccessBridge Engine v2 network-distance results",
        "path": "frontend/public/research-engine-v2/data.json",
    },
    "engine_v3": {
        "label": "AccessBridge Engine v3 facility-opportunity results",
        "path": "frontend/public/research-engine-v3/data.json",
    },
    "methods": {
        "label": "AccessBridge research and network-method documentation",
        "path": "README.md; research/network_accessibility_prototype/README.md",
    },
    "hrsa": {
        "label": "HRSA Health Center Service Delivery and Look-Alike Sites",
        "path": "research/network_accessibility_prototype/inputs/lucas_county/hrsa_source_manifest.json",
    },
}

_EARTH_RADIUS_M = 6_371_008.8
_FACILITY_COLUMNS = {
    "facility_id": "BPHC Assigned Number",
    "site_name": "Site Name",
    "site_address": "Site Address",
    "city": "Site City",
    "state": "Site State Abbreviation",
    "location_type": "Health Center Location Type Description",
    "location_setting": "Health Center Service Delivery Site Location Setting Description",
    "status": "Site Status Description",
    "center_type": "Health Center Type",
    "record_type": "Health Center Type Description",
    "county_fips": "State and County Federal Information Processing Standard Code",
    "longitude": "Geocoding Artifact Address Primary X Coordinate",
    "latitude": "Geocoding Artifact Address Primary Y Coordinate",
}


class ResearchDataError(RuntimeError):
    """Raised when a required published research bundle is missing or invalid."""


class AssistantProviderError(RuntimeError):
    """Provider failure with a safe user-facing message and HTTP status."""

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


def _redact_provider_detail(detail: str, api_key: str) -> str:
    sanitized = detail.replace(api_key, "[redacted]") if api_key else detail
    sanitized = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [redacted]", sanitized)
    sanitized = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}\b", "[redacted]", sanitized)
    sanitized = re.sub(r"(?i)\b(api[_ -]?key|token|secret)\s*[:=]\s*[^\s,;]+", r"\1=[redacted]", sanitized)
    sanitized = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[redacted email]", sanitized, flags=re.IGNORECASE)
    sanitized = re.sub(r"(?<!\w)\+?\d[\d\s().-]{7,}\d(?!\w)", "[redacted phone]", sanitized)
    return sanitized


@dataclass(frozen=True)
class ResearchData:
    areas: dict[str, dict[str, Any]]
    manifest: dict[str, Any]
    engine_v2_rows: dict[str, dict[str, Any]]
    engine_v3_rows: dict[str, dict[str, Any]]
    facilities: list[dict[str, Any]] | None
    facility_provenance: dict[str, Any] | None

    @classmethod
    def load(cls, root: Path = ROOT, facility_input_dir: Path = FACILITY_INPUT_DIR) -> "ResearchData":
        metrics_path = root / METRICS_PATH.relative_to(ROOT)
        manifest_path = root / MANIFEST_PATH.relative_to(ROOT)
        if not metrics_path.is_file() or not manifest_path.is_file():
            raise ResearchDataError(
                "The Lucas County Ohio research bundle is unavailable. Build or restore "
                "frontend/public/ohio-research/metrics.json and manifest.json first."
            )
        try:
            metrics_doc = _read_json(metrics_path)
            manifest = _read_json(manifest_path)
        except (OSError, json.JSONDecodeError) as exc:
            raise ResearchDataError(f"Unable to read the Lucas County research bundle: {exc}") from exc
        if metrics_doc.get("mode") != "ohio_research":
            raise ResearchDataError("The published metrics file is not the Ohio research bundle.")
        if manifest.get("study", {}).get("county_fips") != "39095":
            raise ResearchDataError("The research manifest is not for Lucas County, Ohio.")

        areas: dict[str, dict[str, Any]] = {}
        for row in metrics_doc.get("rows", []):
            zcta = row.get("zcta5")
            if not isinstance(zcta, str) or len(zcta) != 5 or not zcta.isascii() or not zcta.isdigit():
                raise ResearchDataError("The research bundle contains an invalid ZCTA identifier.")
            if zcta in areas:
                raise ResearchDataError(f"The research bundle contains duplicate ZCTA {zcta}.")
            for coordinate in ("centroid_lat", "centroid_lon"):
                value = row.get(coordinate)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ResearchDataError(f"The research bundle has an invalid {coordinate} for ZCTA {zcta}.")
            areas[zcta] = row
        if not areas:
            raise ResearchDataError("The Lucas County research bundle contains no ZCTA records.")
        if manifest.get("row_count") != len(areas):
            raise ResearchDataError("Research manifest and metrics row counts do not match.")

        engine_v2 = _read_optional_json(root / ENGINE_V2_PATH.relative_to(ROOT))
        engine_v3 = _read_optional_json(root / ENGINE_V3_PATH.relative_to(ROOT))
        facilities, provenance = _load_facilities(facility_input_dir)
        return cls(
            areas=areas,
            manifest=manifest,
            engine_v2_rows=_engine_v2_rows(engine_v2),
            engine_v3_rows=_engine_v3_rows(engine_v3),
            facilities=facilities,
            facility_provenance=provenance,
        )

    def source_references(self, *names: str, zcta5s: list[str] | None = None) -> list[dict[str, str]]:
        references: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def add(reference: dict[str, Any]) -> None:
            label = str(reference.get("label") or "Source")
            path = str(reference.get("path") or "")
            url = reference.get("url")
            key = (path, str(url or ""))
            if key in seen:
                return
            seen.add(key)
            item = {"label": label}
            if path:
                item["path"] = path
            if isinstance(url, str) and url.startswith(("https://", "http://")):
                item["url"] = url
            references.append(item)

        for name in names:
            if name != "hrsa":
                add(dict(_CITATIONS[name]))
        if "metrics" in names or "manifest" in names:
            sources = self.manifest.get("sources", {})
            for source_key in ("cdc_places_values", "acs_values", "hrsa_health_centers"):
                source = sources.get(source_key)
                if not isinstance(source, dict):
                    continue
                url = source.get("url")
                if isinstance(url, str):
                    add({"label": str(source.get("dataset_name") or source.get("source") or source_key),
                         "url": url})
                    continue
                responses = source.get("responses")
                if source_key == "acs_values" and isinstance(responses, list):
                    for zcta in zcta5s or []:
                        matching = next((item for item in responses if isinstance(item, dict) and item.get("zcta5") == zcta), None)
                        if matching and isinstance(matching.get("url"), str):
                            add({
                                "label": f"American Community Survey 2023 five-year estimates — ZCTA {zcta}",
                                "url": matching["url"],
                            })
                    continue
                if isinstance(responses, list) and responses:
                    url = responses[0].get("url")
                    if isinstance(url, str):
                        add({"label": str(source.get("dataset_name") or source.get("source") or source_key),
                             "url": url})
        if "hrsa" in names:
            provenance = self.facility_provenance
            if provenance:
                label = "HRSA Health Center Service Delivery and Look-Alike Sites"
                vintage = provenance.get("vintage_label")
                if isinstance(vintage, str) and vintage:
                    label = f"{label} — {vintage}"
                add({
                    "label": label,
                    "path": provenance.get("manifest_name") or _CITATIONS["hrsa"]["path"],
                    "url": provenance.get("source_url"),
                })
            else:
                add(dict(_CITATIONS["hrsa"]))
        return references


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ResearchDataError(f"Expected a JSON object in {path.name}.")
    return value


def _read_optional_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return _read_json(path)
    except (OSError, json.JSONDecodeError) as exc:
        raise ResearchDataError(f"Unable to read {path.name}: {exc}") from exc


def _engine_v2_rows(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = document.get("scenarios", {}).get("all_classes", {}).get("rows", [])
    return {row["zcta5"]: row for row in rows if isinstance(row.get("zcta5"), str)}


def _engine_v3_rows(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = document.get("facility_scenarios", {}).get("all_classes", {}).get("origin_results", [])
    return {row["zcta5"]: row for row in rows if isinstance(row.get("zcta5"), str)}


def _load_facilities(
    input_dir: Path, manifest_name: str = FACILITY_MANIFEST_NAME,
) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None]:
    csv_path = input_dir / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
    manifest_path = input_dir / manifest_name
    if not csv_path.exists() and not manifest_path.exists():
        return None, None
    if not csv_path.is_file() or not manifest_path.is_file():
        raise ResearchDataError(
            f"The HRSA facility CSV and {manifest_name} must both be available."
        )
    try:
        provenance = _read_json(manifest_path)
        source = provenance["source"]
        digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
        if csv_path.stat().st_size != source["bytes"] or digest != source["sha256"]:
            raise ResearchDataError("The HRSA facility CSV does not match its provenance manifest.")
        selected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        source_record_count = 0
        with csv_path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            for row in reader:
                source_record_count += 1
                if (
                    row.get(_FACILITY_COLUMNS["state"], "").strip() != "OH"
                    or row.get(_FACILITY_COLUMNS["county_fips"], "").strip() != "39095"
                    or row.get(_FACILITY_COLUMNS["status"], "").strip() != "Active"
                    or row.get(_FACILITY_COLUMNS["center_type"], "").strip()
                    != "Federally Qualified Health Center (FQHC)"
                    or row.get(_FACILITY_COLUMNS["record_type"], "").strip() != "Service Site"
                ):
                    continue
                facility_id = row.get(_FACILITY_COLUMNS["facility_id"], "").strip()
                latitude = _finite_coordinate(row.get(_FACILITY_COLUMNS["latitude"], ""), -90, 90)
                longitude = _finite_coordinate(row.get(_FACILITY_COLUMNS["longitude"], ""), -180, 180)
                location_type = row.get(_FACILITY_COLUMNS["location_type"], "").strip()
                if not facility_id or facility_id in seen_ids:
                    raise ResearchDataError("The selected HRSA facility records have missing or duplicate IDs.")
                if latitude is None or longitude is None or location_type not in {"Permanent", "Seasonal", "Mobile"}:
                    continue
                seen_ids.add(facility_id)
                selected.append({
                    "facility_id": facility_id,
                    "site_name": row.get(_FACILITY_COLUMNS["site_name"], "").strip() or None,
                    "location_type": location_type,
                    "location_setting": row.get(_FACILITY_COLUMNS["location_setting"], "").strip() or None,
                    "address": row.get(_FACILITY_COLUMNS["site_address"], "").strip() or None,
                    "city": row.get(_FACILITY_COLUMNS["city"], "").strip() or None,
                    "state": "OH",
                    "latitude": latitude,
                    "longitude": longitude,
                })
        expected_source_records = source.get("record_count")
        if expected_source_records is not None and source_record_count != expected_source_records:
            raise ResearchDataError(
                f"HRSA source record-count mismatch: expected {expected_source_records}, found {source_record_count}."
            )
        expected = provenance["selection"]["counts"]["lucas_county_fqhc_service_sites_with_valid_coordinates"]
        if len(selected) != expected:
            raise ResearchDataError(
                f"HRSA facility selection mismatch: expected {expected}, found {len(selected)}."
            )
        return selected, {
            "source_url": source["url"],
            "vintage_label": provenance.get("vintage_label"),
            "retrieved_completed_utc": source.get("retrieved_completed_utc"),
            "retrieved_date": source.get("retrieved_date"),
            "source_record_count": source_record_count,
            "manifest_name": manifest_name,
        }
    except ResearchDataError:
        raise
    except (KeyError, OSError, UnicodeError, csv.Error, json.JSONDecodeError, TypeError) as exc:
        raise ResearchDataError(f"Unable to load the verified HRSA facility source: {exc}") from exc


def _finite_coordinate(value: str, minimum: float, maximum: float) -> float | None:
    try:
        coordinate = float(value)
    except (TypeError, ValueError):
        return None
    return coordinate if math.isfinite(coordinate) and minimum <= coordinate <= maximum else None


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return _EARTH_RADIUS_M * 2 * math.asin(min(1.0, math.sqrt(a)))


def _area_indicators(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "zcta5": row["zcta5"],
        "county_name": row.get("county_name"),
        "indicators": {
            key: {"label": spec["label"], "value": row.get(key), "units": spec["units"]}
            for key, spec in INDICATORS.items()
        },
    }


def _network_measures(data: ResearchData, zcta: str) -> dict[str, Any]:
    v2 = data.engine_v2_rows.get(zcta)
    v3 = data.engine_v3_rows.get(zcta)
    return {
        "engine_v2": ({
            "scenario": "Permanent + Seasonal + Mobile",
            "nearest_facility_id": v2.get("network_nearest_facility_id"),
            "nearest_facility_type": v2.get("network_nearest_facility_location_type"),
            "network_path_distance_m": v2.get("network_path_distance_m"),
            "straight_line_distance_to_selected_facility_m": v2.get("straight_line_distance_to_selected_facility_m"),
            "connection_validation": v2.get("connection_validation"),
        } if v2 else None),
        "engine_v3": ({
            "nearest_facility_id": v3.get("nearest_facility_id"),
            "nearest_facility_type": v3.get("nearest_facility_class"),
            "nearest_network_path_distance_m": v3.get("nearest_network_path_distance_m"),
            "cumulative_facility_opportunities_within_m": v3.get("cumulative_facility_opportunities_within_m"),
            "hansen_count_potential_by_decay_scale_m": v3.get("hansen_count_potential_by_decay_scale_m"),
            "network_status": v3.get("network_status"),
        } if v3 else None),
    }


def execute_tool(data: ResearchData, name: str, arguments: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    if name == "get_zcta_indicators":
        zcta = _zcta(arguments.get("zcta5"))
        row = data.areas.get(zcta)
        if row is None:
            return {"found": False, "zcta5": zcta, "message": "ZCTA is not in this Lucas County study bundle."}, ["metrics"]
        result = _area_indicators(row)
        result["accessibility_measures"] = _network_measures(data, zcta)
        return {"found": True, **result}, ["metrics", "manifest", "engine_v2", "engine_v3"]

    if name == "compare_zctas":
        raw_zctas = arguments.get("zcta5s")
        if not isinstance(raw_zctas, list) or not 2 <= len(raw_zctas) <= 5:
            raise ValueError("Compare requires between 2 and 5 ZCTAs.")
        zctas = [_zcta(value) for value in raw_zctas]
        if len(set(zctas)) != len(zctas):
            raise ValueError("Comparison ZCTAs must be unique.")
        records = []
        missing = []
        for zcta in zctas:
            row = data.areas.get(zcta)
            if row is None:
                missing.append(zcta)
                continue
            record = _area_indicators(row)
            record["accessibility_measures"] = _network_measures(data, zcta)
            records.append(record)
        return {"requested_zctas": zctas, "areas": records, "missing_zctas": missing}, [
            "metrics", "manifest", "engine_v2", "engine_v3"
        ]

    if name == "get_nearby_facilities":
        zcta = _zcta(arguments.get("zcta5"))
        radius_km = _bounded_number(arguments.get("radius_km", 25), "radius_km", 0.1, 100)
        limit = _bounded_int(arguments.get("limit", 5), "limit", 1, 10)
        area = data.areas.get(zcta)
        if area is None:
            return {"found": False, "zcta5": zcta, "facilities": [], "message": "ZCTA is not in this Lucas County study bundle."}, ["metrics"]
        if data.facilities is not None:
            facilities = []
            for facility in data.facilities:
                distance_m = _haversine_m(
                    float(area["centroid_lat"]), float(area["centroid_lon"]),
                    facility["latitude"], facility["longitude"],
                )
                if distance_m <= radius_km * 1000:
                    facilities.append({
                        **facility,
                        "straight_line_distance_km": round(distance_m / 1000, 3),
                        "straight_line_distance_miles": round(distance_m / 1609.344, 3),
                    })
            facilities.sort(key=lambda item: (item["straight_line_distance_km"], item["facility_id"]))
            return {
                "found": True,
                "zcta5": zcta,
                "radius_km": radius_km,
                "distance_method": "Great-circle Haversine distance from Census Gazetteer ZCTA internal point to HRSA site coordinates.",
                "facility_source_vintage": (data.facility_provenance or {}).get("vintage_label"),
                "facilities": facilities[:limit],
                "returned_count": min(len(facilities), limit),
                "matched_count": len(facilities),
                "site_metadata_available": True,
            }, ["metrics", "manifest", "hrsa"]

        candidates = []
        for scenario_name, scenario in _engine_v2_scenarios(data).items():
            row = scenario.get(zcta)
            if not row or not row.get("network_nearest_facility_id"):
                continue
            distance_m = row.get("network_path_distance_m")
            if not isinstance(distance_m, (int, float)) or distance_m > radius_km * 1000:
                continue
            candidates.append({
                "facility_id": row["network_nearest_facility_id"],
                "location_type": row.get("network_nearest_facility_location_type"),
                "network_path_distance_m": distance_m,
                "scenario": scenario_name,
            })
        unique: dict[str, dict[str, Any]] = {}
        for facility in candidates:
            existing = unique.get(facility["facility_id"])
            if existing is None or facility["network_path_distance_m"] < existing["network_path_distance_m"]:
                unique[facility["facility_id"]] = facility
        facilities = sorted(unique.values(), key=lambda item: (item["network_path_distance_m"], item["facility_id"]))[:limit]
        return {
            "found": True,
            "zcta5": zcta,
            "radius_km": radius_km,
            "distance_method": "Precomputed directed road-network path distance; facility names and coordinates are not present in the loaded source bundle.",
            "facilities": facilities,
            "returned_count": len(facilities),
            "matched_count": len(facilities),
            "site_metadata_available": False,
            "data_limitations": ["Only nearest-facility results from available precomputed scenarios can be listed without the verified HRSA facility source CSV."],
        }, ["metrics", "engine_v2"]

    if name == "identify_areas":
        indicator = arguments.get("indicator")
        if indicator not in RANKABLE_INDICATORS:
            raise ValueError(f"indicator must be one of {sorted(RANKABLE_INDICATORS)}")
        limit = _bounded_int(arguments.get("limit", 5), "limit", 1, 10)
        direction = "ascending" if indicator in {
            "facility_opportunities_within_5km",
            "facility_opportunities_within_10km",
            "hansen_count_potential_5km",
        } else "descending"
        ranked = []
        for zcta, row in data.areas.items():
            value = _rank_value(data, zcta, indicator)
            if isinstance(value, (int, float)) and math.isfinite(float(value)):
                ranked.append({"zcta5": zcta, "value": value…4332 tokens truncated…ccess measures does the study use"),
        "phrases": ("accessibility indicators", "access barrier indicators", "healthcare access measures"), "keywords": ("healthcare", "accessibility", "barrier", "indicators", "measures", "hrsa"),
        "evidence_phrases": ("healthcare access-barrier score", "modeled health prevalence", "distance percentile"),
        "source_query": "health indicators socioeconomic insurance HRSA distance accessibility access barrier score limitations",
    },
    {
        "answer": "Engine v2 reports directed road-network path distance to a nearest facility record with snapping and connector details. Engine v3 adds nearest network distance, cumulative facility-record opportunities within selected distance thresholds, and count-based Hansen-style potential. Facility-record counts are not capacity; neither engine establishes service availability or travel time.",
        "aliases": ("what are engine v2 and engine v3", "explain engine v2 and v3", "how do the accessbridge engines differ"),
        "phrases": ("engine v2", "engine v3", "network engine"), "keywords": ("engine", "v2", "v3", "network", "opportunities", "hansen"),
        "evidence_phrases": ("Engine v2", "Engine v3", "facility-record opportunities"),
        "source_query": "Engine v2 directed network path distance Engine v3 facility opportunities Hansen count capacity",
    },
    {
        "answer": "The documented primary association analysis uses pairwise-complete Spearman rank correlations with average ranks for ties and reports no p-values. The separate spatial-statistics prototype documents Moran’s I, Local Moran’s I (LISA), and Getis-Ord Gi* with permutation inference, plus exploratory ecological regression; those analyses are exploratory and non-causal.",
        "aliases": ("what spatial statistics and analytical methods are used", "which statistical methods are used", "explain the spatial analysis methods"),
        "phrases": ("spatial statistics", "analytical methods", "statistical methods"), "keywords": ("spatial", "statistics", "moran", "spearman", "methods", "analysis"),
        "evidence_phrases": ("Spearman rank correlation", "Moran's I", "Getis-Ord Gi*"),
        "source_query": "Spearman rank correlation pairwise complete no p-values Moran LISA Getis Ord Gi permutation inference spatial statistics",
    },
    {
        "answer": "The documentation records source vintages, geographic selection rules, formulas, validation checks, sensitivity analyses, and provenance manifests/checksums for relevant inputs and runs. Reproduction depends on using the documented source versions and method settings; mutable sources such as HRSA require their retrieval date.",
        "aliases": ("how is data provenance documented", "is the research reproducible", "how can the analysis be reproduced"),
        "phrases": ("data provenance", "research reproducibility", "reproduce the analysis"), "keywords": ("provenance", "reproducibility", "reproduce", "sources", "checksums", "validation"),
        "evidence_phrases": ("source vintages", "provenance manifests", "input checksums"),
        "source_query": "data provenance reproducibility source vintages formulas validation sensitivity checksums manifests",
    },
    {
        "answer": "The study is ecological and descriptive, uses area-level estimates, and does not establish individual-level relationships, causality, prediction, or a validated allocation index. PLACES uncertainty is not propagated; results do not adjust for spatial dependence, confounding, or multiple comparisons. Composite results depend on selected indicators, weights, and data availability.",
        "aliases": ("what are the research limitations", "how should results be interpreted", "what uncertainty should be considered"),
        "phrases": ("research limitations", "interpretation and limitations", "study uncertainty"), "keywords": ("limitations", "uncertainty", "interpretation", "causality", "ecological", "descriptive"),
        "evidence_phrases": ("ecological and descriptive", "does not establish causality", "PLACES estimates are modeled"),
        "source_query": "ecological descriptive limitations uncertainty causality spatial dependence confounding multiple comparisons interpretation",
    },
    {
        "answer": "No. Facility records establish that a source dataset contains a listed record under its documented filters. They do not establish that a particular service is offered, currently operating, accepting patients, affordable, eligible for a resident, or available by appointment; record counts are not capacity.",
        "aliases": ("do facility records establish service availability", "do listed facilities mean services are available", "does a facility record prove healthcare services are available"),
        "phrases": ("service availability", "facility records", "available appointments"), "keywords": ("facility", "records", "service", "availability", "capacity", "appointments"),
        "evidence_phrases": ("does not establish that a site offers a particular service", "facility record counts are not capacity"),
        "source_query": "facility records do not establish service availability capacity appointments affordability eligibility operating",
    },
)

_FAQ_MATCH_STOPWORDS = {
    "a", "an", "and", "are", "can", "could", "does", "for", "how", "i", "is", "it", "me", "of", "on",
    "or", "please", "the", "this", "to", "what", "which", "with", "would", "you",
}


def _normalize_faq_text(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _match_faq(query: str) -> dict[str, Any] | None:
    normalized = _normalize_faq_text(query)
    if not normalized:
        return None
    tokens = set(normalized.split())
    scored: list[tuple[float, dict[str, Any]]] = []
    for entry in _FAQ_ENTRIES:
        aliases = {_normalize_faq_text(alias) for alias in entry["aliases"]}
        phrases = {_normalize_faq_text(phrase) for phrase in entry["phrases"]}
        if normalized in aliases:
            return entry
        if any(f" {phrase} " in f" {normalized} " for phrase in phrases):
            query_terms = tokens - _FAQ_MATCH_STOPWORDS
            keyword_overlap = query_terms & set(entry["keywords"])
            query_relevance = len(keyword_overlap) / max(1, len(query_terms))
            if len(keyword_overlap) >= 2 and query_relevance >= 0.6:
                scored.append((0.9, entry))
                continue
        keywords = set(entry["keywords"])
        overlap = len(tokens & keywords)
        coverage = overlap / len(keywords)
        query_terms = tokens - _FAQ_MATCH_STOPWORDS
        query_relevance = overlap / max(1, len(query_terms))
        if overlap >= 3 and coverage >= 0.6 and query_relevance >= 0.6:
            scored.append((coverage, entry))
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored or scored[0][0] < 0.75 or (len(scored) > 1 and scored[0][0] - scored[1][0] < 0.15):
        return None
    return scored[0][1]


def _local_faq_answer(entry: dict[str, Any]) -> dict[str, Any] | None:
    passages = retrieve_documentation(entry["source_query"])
    query_terms = {
        term for term in re.findall(r"[a-z0-9]{3,}", entry["source_query"].casefold())
        if term not in _FAQ_MATCH_STOPWORDS
    }
    passage_terms = {
        term for passage in passages
        for term in re.findall(r"[a-z0-9]{3,}", passage.get("excerpt", "").casefold())
        if term not in _FAQ_MATCH_STOPWORDS
    }
    overlap = query_terms & passage_terms
    has_anchor = any(
        f" {_normalize_faq_text(phrase)} " in f" {_normalize_faq_text(passage.get('excerpt', ''))} "
        for passage in passages
        for phrase in entry["evidence_phrases"]
    )
    if not has_anchor or len(overlap) < 2 or len(overlap) / max(1, len(query_terms)) < 0.15:
        return None
    documented = [{"source": item["source"], "excerpt": item["excerpt"]} for item in passages]
    references = [
        {"label": f"AccessBridge documentation: {item['source']}", "path": item["source"]}
        for item in documented
    ]
    evidence = [{
        "tool": "retrieve_documentation",
        "arguments": {"query": entry["source_query"]},
        "data": {"passages": documented},
        "source_references": references,
    }]
    return {
        "explanation": entry["answer"],
        "supporting_data": evidence,
        "documented_evidence": documented,
        "computed_results": [],
        "ai_interpretation": "Not applicable; this is a locally generated FAQ answer based on documented facts, not AI-generated interpretation.",
        "source_references": references,
        "zcta_ids": [],
        "facility_ids": [],
        "disclaimer": _DISCLAIMER,
    }


def _local_tool_answer(
    data: ResearchData,
    tool: str,
    arguments: dict[str, Any],
    result: dict[str, Any],
    source_names: list[str],
    zctas: list[str],
    explanation: str,
) -> dict[str, Any]:
    computed = {
        "tool": tool,
        "arguments": arguments,
        "data": result,
        "source_references": _tool_sources(data, source_names, zctas),
    }
    passages = retrieve_documentation(_LOCAL_MEASURES_DOCUMENT_QUERY)
    documented = [{"source": item["source"], "excerpt": item["excerpt"]} for item in passages]
    doc_references = [
        {"label": f"AccessBridge documentation: {item['source']}", "path": item["source"]}
        for item in documented
    ]
    references = []
    seen: set[tuple[str, str]] = set()
    for reference in [*doc_references, *computed["source_references"]]:
        key = (reference.get("path", ""), reference.get("url", ""))
        if key not in seen:
            seen.add(key)
            references.append(reference)
    evidence = [{
        "tool": "retrieve_documentation",
        "arguments": {"query": _LOCAL_MEASURES_DOCUMENT_QUERY},
        "data": {"passages": documented},
        "source_references": doc_references,
    }, computed]
    return {
        "explanation": explanation,
        "supporting_data": evidence,
        "documented_evidence": documented,
        "computed_results": [computed],
        "ai_interpretation": "Not applicable; this answer was generated deterministically from local AccessBridge data and documentation.",
        "source_references": references,
        "zcta_ids": sorted(set(_ids_from_evidence([computed], {"zcta5"}) + zctas)),
        "facility_ids": _ids_from_evidence([computed], {"facility_id", "nearest_facility_id", "network_nearest_facility_id"}),
        "disclaimer": _DISCLAIMER,
    }


def _local_comparison_answer(data: ResearchData, zctas: list[str]) -> dict[str, Any]:
    arguments = {"zcta5s": zctas}
    result, source_names = execute_tool(data, "compare_zctas", arguments)
    areas = {area["zcta5"]: area for area in result["areas"]}
    summaries = []
    for zcta in zctas:
        area = areas.get(zcta)
        if area is None:
            summaries.append(f"ZCTA {zcta}: unavailable in the current study bundle")
            continue
        indicators = area["indicators"]
        distance = indicators["nearest_hrsa_center_km"]["value"]
        barrier = indicators["healthcare_access_barrier_score"]["value"]
        network = (area.get("accessibility_measures") or {}).get("engine_v2") or {}
        distance_text = f"{distance:,.3f} km" if isinstance(distance, (int, float)) else "unavailable"
        barrier_text = f"{barrier:,.3f}/100" if isinstance(barrier, (int, float)) else "unavailable"
        network_value = network.get("network_path_distance_m")
        network_text = f"{network_value:,.3f} m" if isinstance(network_value, (int, float)) else "unavailable"
        summaries.append(
            f"ZCTA {zcta}: nearest HRSA site {distance_text} straight-line, access-barrier percentile {barrier_text}, "
            f"Engine v2 network path {network_text}"
        )
    explanation = (
        "Local computed comparison: " + "; ".join(summaries) + ". "
        "The HRSA-distance percentile and network path distance are distinct descriptive measures; neither establishes travel time or causality."
    )
    return _local_tool_answer(data, "compare_zctas", arguments, result, source_names, zctas, explanation)


def _local_facility_answer(data: ResearchData, zcta: str) -> dict[str, Any]:
    arguments = {"zcta5": zcta}
    result, source_names = execute_tool(data, "get_nearby_facilities", arguments)
    facilities = result.get("facilities", [])
    if not result.get("found"):
        explanation = f"I cannot establish nearby facilities because ZCTA {zcta} is not in the current Lucas County study bundle."
    elif result.get("site_metadata_available"):
        if facilities:
            details = []
            for facility in facilities:
                identity = facility.get("site_name") or facility.get("facility_id") or "Facility name unavailable"
                distance = facility.get("straight_line_distance_km")
                distance_text = f"{distance:,.3f} km straight-line" if isinstance(distance, (int, float)) else "distance unavailable"
                details.append(f"{identity} ({facility.get('facility_id', 'ID unavailable')}): {distance_text}")
            explanation = f"The local HRSA lookup found {len(facilities)} facility record(s) within {result['radius_km']:g} km of ZCTA {zcta}: " + "; ".join(details) + ". These records do not establish service availability or capacity."
        else:
            explanation = f"The local HRSA lookup found no facility records within {result['radius_km']:g} km of ZCTA {zcta}. This does not establish that no healthcare services are available."
    elif facilities:
        details = "; ".join(
            f"{facility.get('facility_id', 'Facility ID unavailable')}: "
            f"{facility.get('network_path_distance_m', 'distance unavailable')} m network path"
            for facility in facilities
        )
        explanation = (
            f"The local network results list these nearest facility records for ZCTA {zcta}: {details}. "
            "Site names and coordinates are unavailable in this result bundle; these are network distances, not straight-line distances."
        )
    else:
        explanation = f"No nearby facility records with a distance result are available for ZCTA {zcta} in the current local bundle."
    return _local_tool_answer(data, "get_nearby_facilities", arguments, result, source_names, [zcta], explanation)


def _local_zcta_measures_answer(data: ResearchData, zcta: str) -> dict[str, Any]:
    result, source_names = execute_tool(data, "get_zcta_indicators", {"zcta5": zcta})
    computed = {
        "tool": "get_zcta_indicators",
        "arguments": {"zcta5": zcta},
        "data": result,
        "source_references": _tool_sources(data, source_names, [zcta]),
    }
    passages = retrieve_documentation(_LOCAL_MEASURES_DOCUMENT_QUERY)
    documented = [{"source": item["source"], "excerpt": item["excerpt"]} for item in passages]
    doc_references = [
        {"label": f"AccessBridge documentation: {item['source']}", "path": item["source"]}
        for item in documented
    ]

    if not result.get("found"):
        explanation = f"I cannot establish the available measures because ZCTA {zcta} is not in the current Lucas County study bundle."
    elif not documented:
        explanation = f"I cannot establish the methodology for ZCTA {zcta} because no relevant documentation passage was retrieved. The computed data result is available below."
    else:
        indicators = result["indicators"]
        access = result.get("accessibility_measures") or {}

        def display(value: Any) -> str:
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                return "unavailable"
            return f"{value:.3g}" if 0 < abs(value) < 0.001 else f"{value:,.3f}"

        items = [
            f"nearest HRSA center distance: {display(indicators['nearest_hrsa_center_km']['value'])} km (straight-line)",
            f"healthcare access-barrier score: {display(indicators['healthcare_access_barrier_score']['value'])}/100",
        ]
        v2 = access.get("engine_v2")
        if v2 and v2.get("network_path_distance_m") is not None:
            items.append(f"Engine v2 directed network path distance: {display(v2['network_path_distance_m'])} m")
        v3 = access.get("engine_v3")
        if v3:
            opportunities = v3.get("cumulative_facility_opportunities_within_m") or {}
            if opportunities:
                counts = ", ".join(f"{int(distance) / 1000:g} km: {count}" for distance, count in sorted(opportunities.items(), key=lambda pair: int(pair[0])))
                items.append(f"Engine v3 facility-record opportunities: {counts}")
            potentials = v3.get("hansen_count_potential_by_decay_scale_m") or {}
            if potentials:
                values = ", ".join(f"{int(distance) / 1000:g} km decay: {display(value)}" for distance, value in sorted(potentials.items(), key=lambda pair: int(pair[0])))
                items.append(f"Engine v3 count-based Hansen potential: {values}")
        for key in ("health_need_score", "social_disadvantage_score", "exploratory_composite_score"):
            value = indicators[key]["value"]
            items.append(f"{indicators[key]['label']}: {display(value)} {indicators[key]['units']}")
        explanation = (
            f"For ZCTA {zcta}, the local bundle reports: " + "; ".join(items) + ". "
            "The straight-line HRSA measure differs from the directed network result. These are descriptive area-level measures; "
            "they do not establish travel time, service availability, or facility capacity. Missing values are reported as unavailable."
        )

    references = []
    seen: set[tuple[str, str]] = set()
    for reference in [*doc_references, *computed["source_references"]]:
        key = (reference.get("path", ""), reference.get("url", ""))
        if key not in seen:
            seen.add(key)
            references.append(reference)
    evidence = [{
        "tool": "retrieve_documentation",
        "arguments": {"query": _LOCAL_MEASURES_DOCUMENT_QUERY},
        "data": {"passages": documented},
        "source_references": doc_references,
    }, computed]
    return {
        "explanation": explanation,
        "supporting_data": evidence,
        "documented_evidence": documented,
        "computed_results": [computed],
        "ai_interpretation": "Not applicable; this answer was generated deterministically from local AccessBridge data and documentation.",
        "source_references": references,
        "zcta_ids": [zcta] if result.get("found") else [],
        "facility_ids": _ids_from_evidence([computed], {"facility_id", "nearest_facility_id", "network_nearest_facility_id"}),
        "disclaimer": _DISCLAIMER,
    }


async def _openai_completion(
    client: httpx.AsyncClient,
    api_key: str,
    base_url: str,
    model: str,
    messages: list[dict[str, Any]],
    tool_choice: str,
) -> dict[str, Any]:
    try:
        response = await client.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "messages": messages,
                "tools": _TOOL_DEFINITIONS,
                "tool_choice": tool_choice,
                "temperature": 0.1,
                "max_tokens": 1200,
            },
        )
    except httpx.TimeoutException as exc:
        raise RuntimeError("The model provider request timed out. Please try again.") from exc
    except httpx.RequestError as exc:
        raise RuntimeError(f"Could not reach the model provider: {exc}") from exc
    if response.is_error:
        try:
            error = response.json().get("error", {})
            detail = str(error.get("message", "The model provider rejected the request."))
            code = str(error.get("code") or error.get("type") or "").lower()
        except (ValueError, AttributeError):
            detail = "The model provider rejected the request."
            code = ""
        safe_detail = _redact_provider_detail(detail, api_key)
        _LOGGER.warning("OpenAI provider returned HTTP %s: %s", response.status_code, safe_detail)
        if response.status_code == 429:
            if code == "insufficient_quota" or re.search(r"quota|insufficient.{0,20}credit|billing", detail, re.IGNORECASE):
                raise AssistantProviderError(
                    "AccessBridge AI needs API credits or billing attention. Please contact the service administrator.",
                    503,
                )
            raise AssistantProviderError(
                "AccessBridge AI is temporarily rate limited. Please wait a moment and try again.",
                429,
            )
        raise AssistantProviderError(f"OpenAI API returned HTTP {response.status_code}: {safe_detail}", 502)
    try:
        return response.json()["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("The model provider returned an invalid chat completion.") from exc


async def answer_question(
    data: ResearchData,
    query: str,
    zcta_context: list[str],
) -> dict[str, Any]:
    local_route = _local_query_route(query)
    if local_route is not None:
        intent, zctas = local_route
        if intent == "measures":
            return _local_zcta_measures_answer(data, zctas[0])
        if intent == "compare_zctas":
            return _local_comparison_answer(data, zctas)
        if intent == "get_nearby_facilities":
            return _local_facility_answer(data, zctas[0])

    faq_entry = _match_faq(query)
    if faq_entry is not None:
        faq_answer = _local_faq_answer(faq_entry)
        if faq_answer is not None:
            return faq_answer

    provider, api_key, model, base_url = configured_provider()
    if not api_key:
        key_name = "GEMINI_API_KEY" if provider == "gemini" else "OPENAI_API_KEY"
        raise RuntimeError(f"{key_name} is not configured on the backend.")
    context = ", ".join(zcta_context) if zcta_context else "none"
    documents = retrieve_documentation(query)
    documentation_references = [{"label": f"AccessBridge documentation: {item['source']}", "path": item["source"]} for item in documents]
    documentation_evidence = [{
        "tool": "retrieve_documentation",
        "arguments": {"query": query},
        "data": {"passages": [{"source": item["source"], "excerpt": item["excerpt"]} for item in documents]},
        "source_references": documentation_references,
    }]
    retrieved_context = json.dumps(documentation_evidence[0]["data"], ensure_ascii=False)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": f"{_SYSTEM_PROMPT}\n\nRetrieved documentation (cite only these excerpts): {retrieved_context}"},
        {"role": "user", "content": f"Selected ZCTA context: {context}\n\nResearch question: {query}"},
    ]
    evidence: list[dict[str, Any]] = list(documentation_evidence)
    data_tool_count = 0
    tool_count = 0

    async with httpx.AsyncClient(timeout=httpx.Timeout(50.0, connect=10.0)) as client:
        for _ in range(_MAX_TOOL_ROUNDS):
            tool_choice = "required" if not data_tool_count else "auto"
            if provider == "gemini":
                message = await _gemini_completion(api_key, model, messages, tool_choice)
            else:
                message = await _openai_completion(client, api_key, base_url, model, messages, tool_choice)
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                explanation = message.get("content")
                if not evidence:
                    raise RuntimeError("The assistant did not retrieve any AccessBridge data.")
                if not isinstance(explanation, str) or not explanation.strip():
                    raise RuntimeError("The assistant returned an empty explanation.")
                references = []
                seen: set[tuple[str, str]] = set()
                for item in evidence:
                    for reference in item["source_references"]:
                        key = (reference.get("path", ""), reference.get("url", ""))
                        if key not in seen:
                            seen.add(key)
                            references.append(reference)
                return {
                    "explanation": explanation.strip(),
                    "supporting_data": evidence,
                    "documented_evidence": documentation_evidence[0]["data"]["passages"],
                    "computed_results": [item for item in evidence if item["tool"] != "retrieve_documentation"],
                    "ai_interpretation": explanation.strip(),
                    "source_references": references,
                    "zcta_ids": _ids_from_evidence(evidence, {"zcta5"}),
                    "facility_ids": _ids_from_evidence(
                        evidence, {"facility_id", "nearest_facility_id", "network_nearest_facility_id"}
                    ),
                    "disclaimer": _DISCLAIMER,
                }

            assistant_message = {
                "role": "assistant",
                "content": message.get("content"),
                "tool_calls": tool_calls,
            }
            if provider == "gemini" and "_gemini_model_content" in message:
                assistant_message["_gemini_model_content"] = message["_gemini_model_content"]
            messages.append(assistant_message)
            for call in tool_calls:
                tool_count += 1
                if tool_count > _MAX_TOOL_CALLS:
                    raise RuntimeError("The assistant requested too many data operations.")
                function = call.get("function", {})
                name = function.get("name")
                try:
                    arguments = json.loads(function.get("arguments", "{}"))
                    if not isinstance(arguments, dict):
                        raise ValueError("Tool arguments must be a JSON object.")
                    result, source_names = execute_tool(data, name, arguments)
                    data_tool_count += 1
                    requested_zctas = [arguments["zcta5"]] if isinstance(arguments.get("zcta5"), str) else arguments.get("zcta5s")
                    if not isinstance(requested_zctas, list):
                        requested_zctas = [area["zcta5"] for area in result.get("areas", []) if isinstance(area.get("zcta5"), str)]
                    sources = _tool_sources(data, source_names, requested_zctas if isinstance(requested_zctas, list) else None)
                    evidence.append({
                        "tool": name,
                        "arguments": arguments,
                        "data": result,
                        "source_references": sources,
                    })
                    tool_content = result
                except (ValueError, TypeError, json.JSONDecodeError) as exc:
                    tool_content = {"error": str(exc)}
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": json.dumps(tool_content, ensure_ascii=False, allow_nan=False),
                })
        raise RuntimeError("The assistant reached its tool-call limit before completing an answer.")

