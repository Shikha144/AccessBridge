"""Focused tests for the pinned, offline HRSA FQHC facility export."""
from __future__ import annotations

import csv
import hashlib
import json
import tempfile
from pathlib import Path

import pytest

from pipeline.research import export_hrsa_facilities as exporter


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (
    ROOT
    / "data"
    / "processed"
    / "ohio_research"
    / "runs"
    / "20261111T233311Z"
    / "sources"
    / "hrsa_health_center_sites.csv"
)
SOURCE_MANIFEST = SOURCE.parent.parent / "manifest.json"
CSV_HEADER = [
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
]


def row(**overrides: str) -> dict[str, str]:
    result = {
        "BPHC Assigned Number": "BPS-H80-000001",
        "Site Name": "Sample Health Center",
        "Site Address": "1 Main St",
        "Site City": "Columbus",
        "Site State Abbreviation": "OH",
        "Site Postal Code": "43215",
        "Geocoding Artifact Address Primary X Coordinate": "-82.9988",
        "Geocoding Artifact Address Primary Y Coordinate": "39.9612",
        "Site Status Description": "Active",
        "Health Center Type": exporter.FQHC_TYPE,
        "Health Center Type Description": exporter.SITE_CLASSIFICATION,
        "Health Center Location Type Description": "Permanent",
        "Health Center Service Delivery Site Location Setting Description": "All Other Clinic Types",
    }
    result.update(overrides)
    return result


def test_source_checksum_validation_rejects_changed_source():
    with tempfile.TemporaryDirectory(prefix=".hrsa-hash-test-", dir=ROOT) as temp_dir:
        changed_source = Path(temp_dir) / "source.csv"
        changed_source.write_text("changed source\n", encoding="utf-8")

        with pytest.raises(exporter.ExportError, match="SHA-256 mismatch"):
            exporter.load_source_rows(changed_source)


def test_exact_selection_criteria_and_excluded_categories():
    rows = [
        row(),
        row(**{"BPHC Assigned Number": "inactive", "Site Status Description": "Inactive"}),
        row(**{"BPHC Assigned Number": "other-state", "Site State Abbreviation": "MI"}),
        row(**{"BPHC Assigned Number": "look-alike", "Health Center Type": "Federally Qualified Health Center (FQHC) Look-Alike"}),
        row(**{"BPHC Assigned Number": "admin", "Health Center Type Description": "Administrative"}),
        row(**{"BPHC Assigned Number": "admin-care", "Health Center Type Description": "Administrative/Service Delivery Site"}),
        row(**{"BPHC Assigned Number": "wrong-class", "Health Center Type Description": "Service Delivery site"}),
    ]

    selected = exporter.select_facilities(rows)

    assert [facility["id"] for facility in selected] == ["BPS-H80-000001"]


@pytest.mark.parametrize(
    "longitude,latitude",
    [
        ("", "39.9"),
        ("-82.9", ""),
        ("nan", "39.9"),
        ("-82.9", "inf"),
        ("181", "39.9"),
        ("-82.9", "-91"),
        ("not-a-number", "39.9"),
    ],
)
def test_invalid_or_missing_coordinates_are_excluded(longitude: str, latitude: str):
    selected = exporter.select_facilities(
        [
            row(
                **{
                    "Geocoding Artifact Address Primary X Coordinate": longitude,
                    "Geocoding Artifact Address Primary Y Coordinate": latitude,
                }
            )
        ]
    )
    assert selected == []


def test_duplicate_source_ids_in_selected_records_fail():
    with pytest.raises(exporter.ExportError, match="Duplicate BPHC Assigned Number"):
        exporter.select_facilities([row(), row(**{"Site Name": "Another Site"})])


def test_geojson_uses_longitude_latitude_order_and_preserves_feature_attributes():
    facilities = exporter.select_facilities([row()])
    feature = exporter.to_feature_collection(facilities)["features"][0]

    assert feature["id"] == "BPS-H80-000001"
    assert feature["geometry"]["coordinates"] == [-82.9988, 39.9612]
    assert feature["properties"]["latitude"] == 39.9612
    assert feature["properties"]["longitude"] == -82.9988
    assert feature["properties"]["bphc_assigned_number"] == "BPS-H80-000001"
    assert "data_provenance" not in feature["properties"]


def test_missing_optional_facility_fields_remain_null():
    facility = exporter.select_facilities(
        [
            row(
                **{
                    "Site Name": "",
                    "Site Address": "",
                    "Site City": "",
                    "Site Postal Code": "",
                    "Health Center Service Delivery Site Location Setting Description": "",
                }
            )
        ]
    )[0]

    assert facility["site_name"] is None
    assert facility["street_address"] is None
    assert facility["city"] is None
    assert facility["zip"] is None
    assert facility["site_setting_description"] is None


def test_co_located_facilities_remain_individual_features():
    facilities = exporter.select_facilities(
        [
            row(**{"BPHC Assigned Number": "BPS-H80-000001"}),
            row(**{"BPHC Assigned Number": "BPS-H80-000002", "Site Name": "Mobile Unit"}),
        ]
    )
    collection = exporter.to_feature_collection(facilities)

    assert len(collection["features"]) == 2
    assert {feature["id"] for feature in collection["features"]} == {
        "BPS-H80-000001",
        "BPS-H80-000002",
    }
    assert collection["features"][0]["geometry"]["coordinates"] == collection["features"][1]["geometry"]["coordinates"]


def test_snapshot_acceptance_checks_enforce_all_expected_counts():
    with pytest.raises(exporter.ExportError, match="acceptance checks failed"):
        exporter.validate_snapshot(exporter.select_facilities([row()]))


def test_archived_snapshot_matches_expected_counts_and_source_is_unchanged():
    before_hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    rows, source_hash = exporter.load_source_rows(SOURCE)
    assert source_hash == exporter.EXPECTED_SOURCE_SHA256
    facilities = exporter.select_facilities(rows)
    checks = exporter.validate_snapshot(facilities)

    assert checks == {
        "selected_records": 560,
        "unique_coordinate_pairs": 510,
        "multi_record_coordinate_groups": 24,
        "excess_records_in_multi_record_groups": 50,
        "location_type_counts": {"Mobile Van": 56, "Permanent": 369, "Seasonal": 135},
    }
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == before_hash


def test_serialization_is_deterministic_and_output_contains_no_repeated_provenance():
    facilities = exporter.select_facilities(
        [
            row(**{"BPHC Assigned Number": "BPS-H80-000002"}),
            row(**{"BPHC Assigned Number": "BPS-H80-000001"}),
        ]
    )
    serialized_first = exporter.serialize_json(exporter.to_feature_collection(facilities))
    serialized_second = exporter.serialize_json(
        exporter.to_feature_collection(exporter.select_facilities(list(reversed([
            row(**{"BPHC Assigned Number": "BPS-H80-000002"}),
            row(**{"BPHC Assigned Number": "BPS-H80-000001"}),
        ]))))
    )

    assert serialized_first == serialized_second
    assert b'"data_provenance"' not in serialized_first


def test_export_writes_separate_dataset_manifest_and_refuses_overwrite():
    with tempfile.TemporaryDirectory(prefix=".hrsa-export-test-", dir=ROOT) as temp_dir:
        output_dir = Path(temp_dir)
        geojson_path, manifest_path, manifest = exporter.export(
            SOURCE, SOURCE_MANIFEST, output_dir
        )
        geojson_bytes = geojson_path.read_bytes()

        assert manifest["source_sha256"] == exporter.EXPECTED_SOURCE_SHA256
        assert manifest["record_count"] == 560
        assert manifest["output"]["sha256"] == hashlib.sha256(geojson_bytes).hexdigest()
        assert "pending" in manifest["status"]
        assert json.loads(manifest_path.read_text(encoding="utf-8"))["snapshot_checks"] == manifest["snapshot_checks"]
        with pytest.raises(exporter.ExportError, match="Refusing to overwrite"):
            exporter.export(SOURCE, SOURCE_MANIFEST, output_dir)
