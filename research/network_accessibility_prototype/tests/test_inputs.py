from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path

import pytest

from accessbridge_network_prototype.analysis import (
    PrototypeInputError,
    load_demand_locations,
    load_facilities,
    select_facilities,
)


def facility_row(**overrides: str) -> dict[str, str]:
    row = {
        "BPHC Assigned Number": "BPS-H80-000001",
        "Site Name": "Sample Health Center",
        "Site State Abbreviation": "OH",
        "Site Status Description": "Active",
        "Health Center Type": "Federally Qualified Health Center (FQHC)",
        "Health Center Type Description": "Service Site",
        "Health Center Location Type Description": "Permanent",
        "Health Center Service Delivery Site Location Setting Description": "Freestanding",
        "State and County Federal Information Processing Standard Code": "39095",
        "Geocoding Artifact Address Primary X Coordinate": "-83.537867",
        "Geocoding Artifact Address Primary Y Coordinate": "41.652805",
    }
    row.update(overrides)
    return row


def test_current_hrsa_and_acs_sources_match_pinned_manifests():
    facilities, hrsa = load_facilities()
    demands, acs = load_demand_locations()

    assert hrsa["selected_record_count"] == 41
    assert hrsa["selected_unique_facility_ids"] == 41
    assert hrsa["selected_unique_coordinate_pairs"] == 28
    assert hrsa["duplicate_coordinate_groups"] == 2
    assert hrsa["excess_records_at_duplicate_coordinates"] == 13
    assert "Do not deduplicate records by coordinates" in hrsa["coordinate_deduplication"]
    assert hrsa["selected_location_type_counts"] == {
        "Mobile": 14,
        "Permanent": 17,
        "Seasonal": 10,
    }
    assert len(facilities) == 41
    assert len(demands) == 26
    assert acs["population_estimate_sum"] == 424_963
    assert len({location["zcta5"] for location in demands}) == 26


def test_facility_selection_uses_current_classification_and_keeps_colocated_records():
    colocated = "-83.5"
    selected = select_facilities(
        [
            facility_row(
                **{
                    "BPHC Assigned Number": "PERMANENT",
                    "Geocoding Artifact Address Primary X Coordinate": colocated,
                }
            ),
            facility_row(
                **{
                    "BPHC Assigned Number": "SEASONAL",
                    "Health Center Location Type Description": "Seasonal",
                    "Geocoding Artifact Address Primary X Coordinate": colocated,
                }
            ),
            facility_row(
                **{
                    "BPHC Assigned Number": "MOBILE",
                    "Health Center Location Type Description": "Mobile",
                    "Geocoding Artifact Address Primary X Coordinate": colocated,
                }
            ),
            facility_row(**{"BPHC Assigned Number": "INACTIVE", "Site Status Description": "Inactive"}),
            facility_row(
                **{
                    "BPHC Assigned Number": "LOOKALIKE",
                    "Health Center Type": "Federally Qualified Health Center (FQHC) Look-Alike",
                }
            ),
            facility_row(
                **{
                    "BPHC Assigned Number": "OLD_CLASS",
                    "Health Center Type Description": "Service Delivery Site",
                }
            ),
        ]
    )

    assert [facility["facility_id"] for facility in selected] == [
        "PERMANENT",
        "SEASONAL",
        "MOBILE",
    ]
    assert len({(facility["longitude"], facility["latitude"]) for facility in selected}) == 1


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("Geocoding Artifact Address Primary X Coordinate", ""),
        ("Geocoding Artifact Address Primary X Coordinate", "181"),
        ("Geocoding Artifact Address Primary Y Coordinate", "nan"),
        ("Geocoding Artifact Address Primary Y Coordinate", "-91"),
    ],
)
def test_selected_facility_with_invalid_coordinates_fails_explicitly(field: str, value: str):
    with pytest.raises(PrototypeInputError, match="coordinate"):
        select_facilities([facility_row(**{field: value})])


def test_duplicate_bphc_identifiers_fail_but_duplicate_coordinates_are_allowed():
    first = facility_row(**{"BPHC Assigned Number": "FIRST"})
    second = facility_row(
        **{
            "BPHC Assigned Number": "SECOND",
            "Health Center Location Type Description": "Mobile",
        }
    )
    assert len(select_facilities([first, second])) == 2
    with pytest.raises(PrototypeInputError, match="Duplicate selected facility identifier"):
        select_facilities(
            [first, facility_row(**{"BPHC Assigned Number": "FIRST", "Site Name": "Duplicate ID"})]
        )


def test_hrsa_source_checksum_mismatch_is_rejected():
    project_dir = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix=".hrsa-hash-test-", dir=project_dir) as directory:
        input_dir = Path(directory)
        source_path = input_dir / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
        source_path.write_text("changed", encoding="utf-8")
        (input_dir / "hrsa_source_manifest.json").write_text(
            json.dumps({"source": {"bytes": 7, "sha256": "0" * 64}}),
            encoding="utf-8",
        )
        with pytest.raises(PrototypeInputError, match="SHA-256 mismatch"):
            load_facilities(input_dir)


def test_demand_source_hash_mismatch_is_rejected():
    project_dir = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix=".acs-hash-test-", dir=project_dir) as directory:
        input_dir = Path(directory)
        (input_dir / "acs.dat").write_bytes(b"a")
        (input_dir / "demand.json").write_bytes(b"x")
        manifest = {
            "source": {
                "original_filename": "acs.dat",
                "bytes": 1,
                "sha256": hashlib.sha256(b"a").hexdigest(),
            },
            "derived_input": {
                "path": "demand.json",
                "bytes": 1,
                "sha256": "0" * 64,
            },
        }
        (input_dir / "acs_source_manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
        with pytest.raises(PrototypeInputError, match="SHA-256 mismatch"):
            load_demand_locations(input_dir)
