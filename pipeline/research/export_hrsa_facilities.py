"""Export the approved archived Ohio FQHC service-delivery subset for internal staging."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from typing import Iterable, Mapping


EXPECTED_SOURCE_SHA256 = "142e198931ff3f23802ddba071eda45abb10778af115d0c7c6841210d9f99f37"
SOURCE_URL = (
    "https://data.hrsa.gov/DataDownload/DD_Files/"
    "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
)
DATASET_NAME = "HRSA Health Center Service Delivery and Look-Alike Sites"
FQHC_TYPE = "Federally Qualified Health Center (FQHC)"
SITE_CLASSIFICATION = "Service Delivery Site"
LOCATION_TYPE_COUNTS = {"Permanent": 369, "Seasonal": 135, "Mobile Van": 56}

REQUIRED_COLUMNS = {
    "BPHC Assigned Number",
    "Site Name",
    "Site Address",
    "Site City",
    "Site State Abbreviation",
    "Site Postal Code",
    "Geocoding Artifact Address Primary X Coordinate",
    "Geocoding Artifact Address Primary Y Coordinate",
    "Site Status Description",
    "Health Center Type",
    "Health Center Type Description",
    "Health Center Location Type Description",
    "Health Center Service Delivery Site Location Setting Description",
}


class ExportError(ValueError):
    """Raised when source integrity or snapshot validation fails."""


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_source_path() -> Path:
    return (
        project_root()
        / "data"
        / "processed"
        / "ohio_research"
        / "runs"
        / "20261111T233311Z"
        / "sources"
        / "hrsa_health_center_sites.csv"
    )


def default_source_manifest_path(source_path: Path) -> Path:
    return source_path.parent.parent / "manifest.json"


def default_output_dir() -> Path:
    return project_root() / "data" / "processed" / "ohio_research" / "staging"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_source_hash(source_path: Path) -> str:
    actual = sha256_file(source_path)
    if actual != EXPECTED_SOURCE_SHA256:
        raise ExportError(
            f"Archived HRSA source SHA-256 mismatch: expected "
            f"{EXPECTED_SOURCE_SHA256}, got {actual}; refusing to process"
        )
    return actual


def _text(row: Mapping[str, str], key: str) -> str:
    return (row.get(key) or "").strip()


def _coordinate(row: Mapping[str, str], key: str, minimum: float, maximum: float) -> float | None:
    raw = _text(row, key)
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if not math.isfinite(value) or not minimum <= value <= maximum:
        return None
    return value


def select_facilities(rows: Iterable[Mapping[str, str]]) -> list[dict[str, object]]:
    """Select and normalize only the exact approved FQHC service-delivery records."""
    selected: list[dict[str, object]] = []
    seen_ids: set[str] = set()

    for row in rows:
        if (
            _text(row, "Site State Abbreviation") != "OH"
            or _text(row, "Site Status Description") != "Active"
            or _text(row, "Health Center Type") != FQHC_TYPE
            or _text(row, "Health Center Type Description") != SITE_CLASSIFICATION
        ):
            continue

        longitude = _coordinate(
            row, "Geocoding Artifact Address Primary X Coordinate", -180, 180
        )
        latitude = _coordinate(
            row, "Geocoding Artifact Address Primary Y Coordinate", -90, 90
        )
        if longitude is None or latitude is None:
            continue

        assigned_number = _text(row, "BPHC Assigned Number")
        if not assigned_number:
            raise ExportError("Selected FQHC service-delivery record has no BPHC Assigned Number")
        if assigned_number in seen_ids:
            raise ExportError(f"Duplicate BPHC Assigned Number in selected records: {assigned_number}")
        seen_ids.add(assigned_number)

        selected.append(
            {
                "id": assigned_number,
                "site_name": _text(row, "Site Name") or None,
                "street_address": _text(row, "Site Address") or None,
                "city": _text(row, "Site City") or None,
                "state": _text(row, "Site State Abbreviation") or None,
                "zip": _text(row, "Site Postal Code") or None,
                "latitude": latitude,
                "longitude": longitude,
                "site_status": _text(row, "Site Status Description"),
                "health_center_type": _text(row, "Health Center Type"),
                "site_classification": _text(row, "Health Center Type Description"),
                "location_type": _text(row, "Health Center Location Type Description") or None,
                "site_setting_description": (
                    _text(row, "Health Center Service Delivery Site Location Setting Description")
                    or None
                ),
            }
        )

    return sorted(selected, key=lambda facility: str(facility["id"]))


def validate_snapshot(facilities: list[dict[str, object]]) -> dict[str, object]:
    ids = [str(facility["id"]) for facility in facilities]
    if len(ids) != len(set(ids)):
        raise ExportError("Selected facilities contain duplicate BPHC Assigned Numbers")

    coordinate_counts: Counter[tuple[float, float]] = Counter(
        (float(facility["longitude"]), float(facility["latitude"]))
        for facility in facilities
    )
    multi_record_groups = [count for count in coordinate_counts.values() if count > 1]
    location_type_counts = dict(
        sorted(Counter(str(facility["location_type"]) for facility in facilities).items())
    )
    checks = {
        "selected_records": len(facilities),
        "unique_coordinate_pairs": len(coordinate_counts),
        "multi_record_coordinate_groups": len(multi_record_groups),
        "excess_records_in_multi_record_groups": sum(count - 1 for count in multi_record_groups),
        "location_type_counts": location_type_counts,
    }
    expected = {
        "selected_records": 560,
        "unique_coordinate_pairs": 510,
        "multi_record_coordinate_groups": 24,
        "excess_records_in_multi_record_groups": 50,
        "location_type_counts": LOCATION_TYPE_COUNTS,
    }
    if checks != expected:
        raise ExportError(
            f"Archived HRSA snapshot acceptance checks failed: expected {expected}, got {checks}"
        )
    return checks


def to_feature_collection(facilities: list[dict[str, object]]) -> dict[str, object]:
    features: list[dict[str, object]] = []
    for facility in facilities:
        props = {key: value for key, value in facility.items() if key != "id"}
        props["bphc_assigned_number"] = facility["id"]
        features.append(
            {
                "type": "Feature",
                "id": facility["id"],
                "geometry": {
                    "type": "Point",
                    "coordinates": [facility["longitude"], facility["latitude"]],
                },
                "properties": props,
            }
        )
    return {
        "type": "FeatureCollection",
        "name": "Ohio HRSA FQHC service-delivery locations",
        "features": features,
    }


def serialize_json(document: Mapping[str, object]) -> bytes:
    return (json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode(
        "utf-8"
    )


def load_source_rows(source_path: Path) -> tuple[list[dict[str, str]], str]:
    source_hash = verify_source_hash(source_path)
    with source_path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        columns = set(reader.fieldnames or [])
        missing = sorted(REQUIRED_COLUMNS - columns)
        if missing:
            raise ExportError(f"Archived HRSA source is missing required columns: {missing}")
        rows = list(reader)
    return rows, source_hash


def load_source_manifest(manifest_path: Path, source_hash: str) -> dict[str, object]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ExportError(f"Could not read archived source manifest {manifest_path}: {error}") from error

    hrsa = manifest.get("sources", {}).get("hrsa_health_centers", {})
    if hrsa.get("sha256") != source_hash:
        raise ExportError(
            "Archived source manifest checksum does not match the verified HRSA CSV; refusing "
            "to write output"
        )
    return hrsa


def build_output_manifest(
    source_path: Path,
    source_metadata: Mapping[str, object],
    source_hash: str,
    facilities: list[dict[str, object]],
    snapshot_checks: Mapping[str, object],
    geojson_bytes: bytes,
) -> dict[str, object]:
    return {
        "status": "internal staging only; HRSA redistribution clarification pending",
        "dataset": DATASET_NAME,
        "publisher": "U.S. Health Resources and Services Administration, Bureau of Primary Health Care",
        "source_url": SOURCE_URL,
        "source_archive_path": source_path.as_posix(),
        "source_retrieved_utc": source_metadata.get("retrieved_utc"),
        "source_sha256": source_hash,
        "source_vintage": source_metadata.get("vintage"),
        "selection": {
            "site_state_abbreviation": "OH",
            "site_status_description": "Active",
            "health_center_type": FQHC_TYPE,
            "health_center_type_description": SITE_CLASSIFICATION,
            "coordinates": "finite geographic longitude/latitude in valid ranges",
            "exclusions": [
                "FQHC Look-Alike",
                "Administrative",
                "Administrative/Service Delivery Site",
                "inactive records",
                "missing, non-finite, or out-of-range coordinates",
            ],
        },
        "record_count": len(facilities),
        "snapshot_checks": dict(snapshot_checks),
        "output": {
            "filename": "hrsa_facilities.geojson",
            "sha256": hashlib.sha256(geojson_bytes).hexdigest(),
            "format": "GeoJSON FeatureCollection with one Point per source record",
        },
        "attribution_recommendation": (
            "Source: U.S. Health Resources and Services Administration (HRSA), Bureau of "
            "Primary Health Care (BPHC), Health Center Service Delivery and Look-Alike Sites. "
            "Subset: active Ohio FQHC records classified as Service Delivery Site."
        ),
        "reuse_note": (
            "HRSA redistribution permission has not been confirmed. This artifact is internal "
            "staging data and is not approved public data."
        ),
    }


def export(
    source_path: Path,
    source_manifest_path: Path,
    output_dir: Path,
) -> tuple[Path, Path, dict[str, object]]:
    rows, source_hash = load_source_rows(source_path)
    source_metadata = load_source_manifest(source_manifest_path, source_hash)
    facilities = select_facilities(rows)
    snapshot_checks = validate_snapshot(facilities)
    geojson_bytes = serialize_json(to_feature_collection(facilities))
    output_manifest = build_output_manifest(
        source_path,
        source_metadata,
        source_hash,
        facilities,
        snapshot_checks,
        geojson_bytes,
    )
    manifest_bytes = serialize_json(output_manifest)

    geojson_path = output_dir / "hrsa_facilities.geojson"
    manifest_path = output_dir / "hrsa_facilities.manifest.json"
    if geojson_path.exists() or manifest_path.exists():
        existing = [path.name for path in (geojson_path, manifest_path) if path.exists()]
        raise ExportError(f"Refusing to overwrite existing staging output(s): {existing}")
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        with geojson_path.open("xb") as output:
            output.write(geojson_bytes)
        with manifest_path.open("xb") as output:
            output.write(manifest_bytes)
    except OSError:
        geojson_path.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)
        raise
    return geojson_path, manifest_path, output_manifest


def main() -> int:
    source_path = default_source_path()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=source_path)
    parser.add_argument(
        "--source-manifest", type=Path, default=default_source_manifest_path(source_path)
    )
    parser.add_argument("--output-dir", type=Path, default=default_output_dir())
    args = parser.parse_args()

    geojson_path, manifest_path, manifest = export(
        args.source, args.source_manifest, args.output_dir
    )
    print(f"Exported {manifest['record_count']} HRSA FQHC facilities to {geojson_path}")
    print(f"Dataset-level provenance: {manifest_path}")
    print(f"GeoJSON SHA-256: {manifest['output']['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
