import csv
import hashlib
import io
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

from backend import assistant_service
from scripts import provision_hrsa_data as provisioner
from scripts.provision_hrsa_data import ProvisioningError, main, provision_hrsa_data


def facility_csv() -> bytes:
    fields = list(assistant_service._FACILITY_COLUMNS.values())
    row = {field: "" for field in fields}
    row.update({
        "BPHC Assigned Number": "BPHC-1",
        "Site Name": "Lucas Test Health Center",
        "Site State Abbreviation": "OH",
        "State and County Federal Information Processing Standard Code": "39095",
        "Site Status Description": "Active",
        "Health Center Type": "Federally Qualified Health Center (FQHC)",
        "Health Center Type Description": "Service Site",
        "Geocoding Artifact Address Primary X Coordinate": "-83.55",
        "Geocoding Artifact Address Primary Y Coordinate": "41.65",
        "Health Center Location Type Description": "Permanent",
    })
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerow(row)
    return stream.getvalue().encode("utf-8")


def write_manifest(path: Path, payload: bytes, *, expected_hash: str | None = None, expected_size: int | None = None) -> None:
    path.write_text(json.dumps({
        "vintage_label": "Test HRSA source vintage 2026-12-21",
        "source": {
            "url": "https://data.hrsa.gov/DataDownload/Health_Center.csv",
            "bytes": expected_size if expected_size is not None else len(payload),
            "sha256": expected_hash or hashlib.sha256(payload).hexdigest(),
            "record_count": 1,
            "header_column_count": len(assistant_service._FACILITY_COLUMNS),
        },
        "selection": {"counts": {"lucas_county_fqhc_service_sites_with_valid_coordinates": 1}},
    }), encoding="utf-8")


def test_build_download_verifies_and_publishes_the_pinned_csv(tmp_path):
    payload = facility_csv()
    manifest_path = tmp_path / "hrsa_manifest.json"
    destination = tmp_path / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
    write_manifest(manifest_path, payload)
    called = []

    def fake_open(url: str, timeout: int):
        called.append((url, timeout))
        return io.BytesIO(payload)

    result = provision_hrsa_data(
        "https://assets.example/releases/hrsa-2026-12-21.csv",
        manifest_path,
        destination,
        opener=fake_open,
    )

    assert destination.read_bytes() == payload
    assert result["bytes"] == len(payload)
    assert result["record_count"] == 1
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    assert called == [("https://assets.example/releases/hrsa-2026-12-21.csv", 120)]


def test_build_download_requires_a_versioned_asset_url(tmp_path):
    payload = facility_csv()
    manifest_path = tmp_path / "hrsa_manifest.json"
    write_manifest(manifest_path, payload)

    with pytest.raises(ProvisioningError, match="identify the 2026-12-21 source version"):
        provision_hrsa_data(
            "https://assets.example/releases/latest.csv",
            manifest_path,
            tmp_path / "facility.csv",
            opener=lambda *args, **kwargs: io.BytesIO(payload),
        )


def test_private_github_release_download_uses_separate_bearer_token(tmp_path):
    payload = facility_csv()
    manifest_path = tmp_path / "hrsa_manifest.json"
    destination = tmp_path / "facility.csv"
    write_manifest(manifest_path, payload)
    calls = []
    asset_url = "https://api.github.com/repos/Shikha144/AccessBridge/releases/assets/123456"

    def fake_open(request: Request, timeout: int):
        calls.append(request)
        return io.BytesIO(payload)

    result = provision_hrsa_data(
        asset_url,
        manifest_path,
        destination,
        opener=fake_open,
        github_token="github-test-token",
    )

    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    assert destination.read_bytes() == payload
    assert calls[0].full_url == asset_url
    assert calls[0].get_header("Authorization") == "Bearer github-test-token"
    assert calls[0].get_header("Accept") == "application/octet-stream"


def test_private_github_release_requires_token_before_download(tmp_path):
    payload = facility_csv()
    manifest_path = tmp_path / "hrsa_manifest.json"
    write_manifest(manifest_path, payload)
    called = []

    with pytest.raises(ProvisioningError, match="ACCESSBRIDGE_GITHUB_TOKEN is required"):
        provision_hrsa_data(
            "https://api.github.com/repos/Shikha144/AccessBridge/releases/assets/123456",
            manifest_path,
            tmp_path / "facility.csv",
            opener=lambda *args, **kwargs: called.append(True),
        )

    assert called == []


def test_private_github_authorization_failure_is_sanitized(tmp_path):
    payload = facility_csv()
    manifest_path = tmp_path / "hrsa_manifest.json"
    write_manifest(manifest_path, payload)
    asset_url = "https://api.github.com/repos/Shikha144/AccessBridge/releases/assets/123456"
    token = "github-private-test-token"

    def reject_request(*args, **kwargs):
        raise HTTPError(asset_url, 403, f"Forbidden {token}", {}, io.BytesIO(token.encode()))

    with pytest.raises(ProvisioningError, match="authorization failed \\(HTTP 403\\)") as raised:
        provision_hrsa_data(asset_url, manifest_path, tmp_path / "facility.csv", opener=reject_request, github_token=token)

    assert token not in str(raised.value)


@pytest.mark.parametrize("mismatch", ["checksum", "size"])
def test_build_download_rejects_integrity_mismatch_and_keeps_previous_file(tmp_path, mismatch):
    payload = facility_csv()
    manifest_path = tmp_path / "hrsa_manifest.json"
    destination = tmp_path / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
    destination.write_bytes(b"previous verified file")
    write_manifest(
        manifest_path,
        payload,
        expected_hash="0" * 64 if mismatch == "checksum" else None,
        expected_size=len(payload) + 1 if mismatch == "size" else None,
    )

    with pytest.raises(ProvisioningError, match="SHA-256|file size"):
        provision_hrsa_data(
            "https://assets.example/releases/hrsa-2026-12-21.csv",
            manifest_path,
            destination,
            opener=lambda *args, **kwargs: io.BytesIO(payload),
        )

    assert destination.read_bytes() == b"previous verified file"


def test_build_download_fails_cleanly_when_asset_is_missing(tmp_path, monkeypatch, capsys):
    payload = facility_csv()
    manifest_path = tmp_path / "hrsa_manifest.json"
    write_manifest(manifest_path, payload)
    monkeypatch.setenv("ACCESSBRIDGE_HRSA_ASSET_URL", "")

    assert main() == 1
    assert "ACCESSBRIDGE_HRSA_ASSET_URL is not configured" in capsys.readouterr().err

    with pytest.raises(ProvisioningError, match="unavailable or invalid"):
        provision_hrsa_data(
            "https://assets.example/releases/hrsa-2026-12-21.csv?token=private-value",
            manifest_path,
            tmp_path / "facility.csv",
            opener=lambda *args, **kwargs: (_ for _ in ()).throw(URLError("private-value")),
        )


def test_provisioned_csv_loads_through_backend_startup_loader(tmp_path):
    payload = facility_csv()
    manifest_path = tmp_path / "hrsa_manifest.json"
    destination = tmp_path / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
    write_manifest(manifest_path, payload)
    provision_hrsa_data(
        "https://assets.example/releases/hrsa-2026-12-21.csv",
        manifest_path,
        destination,
        opener=lambda *args, **kwargs: io.BytesIO(payload),
    )

    facilities, provenance = assistant_service._load_facilities(tmp_path, "hrsa_manifest.json")

    assert [facility["facility_id"] for facility in facilities] == ["BPHC-1"]
    assert provenance["vintage_label"] == "Test HRSA source vintage 2026-12-21"


def test_render_environment_provisions_exact_backend_path_and_manifest(tmp_path, monkeypatch):
    payload = facility_csv()
    input_dir = tmp_path / "research/network_accessibility_prototype/inputs/lucas_county"
    input_dir.mkdir(parents=True)
    manifest_name = "hrsa_source_manifest_backend_2026-12-21.json"
    manifest_path = input_dir / manifest_name
    write_manifest(manifest_path, payload)
    requests = []

    def fake_open(request, timeout):
        requests.append((request, timeout))
        return io.BytesIO(payload)

    monkeypatch.setattr(provisioner, "ROOT", tmp_path)
    monkeypatch.setattr(provisioner, "urlopen", fake_open)
    monkeypatch.setenv("ACCESSBRIDGE_HRSA_INPUT_DIR", "research/network_accessibility_prototype/inputs/lucas_county")
    monkeypatch.setenv("ACCESSBRIDGE_HRSA_MANIFEST", manifest_name)
    monkeypatch.setenv(
        "ACCESSBRIDGE_HRSA_ASSET_URL",
        "https://api.github.com/repos/Shikha144/AccessBridge/releases/assets/123456",
    )
    monkeypatch.setenv("ACCESSBRIDGE_GITHUB_TOKEN", "test-token")

    assert main() == 0

    csv_path = input_dir / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
    assert csv_path.read_bytes() == payload
    assert requests[0][0].get_header("Authorization") == "Bearer test-token"
    assert requests[0][0].full_url.endswith("/releases/assets/123456")
    assert requests[0][1] == 120

    facilities, provenance = assistant_service._load_facilities(input_dir, manifest_name)
    assert [facility["facility_id"] for facility in facilities] == ["BPHC-1"]
    assert provenance["manifest_name"] == manifest_name


def test_backend_missing_error_names_configured_manifest(tmp_path):
    manifest_name = "hrsa_source_manifest_backend_2026-12-21.json"
    (tmp_path / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv").write_bytes(facility_csv())
    with pytest.raises(assistant_service.ResearchDataError) as raised:
        assistant_service._load_facilities(tmp_path, manifest_name)

    assert manifest_name in str(raised.value)

