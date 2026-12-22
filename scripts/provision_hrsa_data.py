"""Provision the pinned HRSA CSV into a Render build artifact."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import BinaryIO, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT_DIR = Path("research/network_accessibility_prototype/inputs/lucas_county")
DEFAULT_MANIFEST = "hrsa_source_manifest_backend_2026-12-21.json"
CSV_FILENAME = "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
CHUNK_SIZE = 1024 * 1024


class ProvisioningError(RuntimeError):
    """Safe build failure that does not include the configured asset URL."""


def _input_directory() -> Path:
    configured = Path(os.getenv("ACCESSBRIDGE_HRSA_INPUT_DIR", str(DEFAULT_INPUT_DIR)))
    return configured if configured.is_absolute() else ROOT / configured


def provision_hrsa_data(
    asset_url: str,
    manifest_path: Path,
    destination: Path,
    opener: Callable[..., BinaryIO] | None = None,
    github_token: str | None = None,
) -> dict[str, int | str]:
    """Download a fixed external copy and verify it before atomically publishing it."""
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        source = manifest["source"]
        expected_size = source["bytes"]
        expected_hash = source["sha256"].lower()
        expected_records = source["record_count"]
        expected_columns = source.get("header_column_count")
        upstream_url = source["url"]
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, AttributeError, TypeError) as exc:
        raise ProvisioningError("The configured HRSA provenance manifest is invalid or unavailable.") from None

    parsed_url = urlparse(asset_url)
    if parsed_url.scheme not in {"https"} or not parsed_url.netloc:
        raise ProvisioningError("ACCESSBRIDGE_HRSA_ASSET_URL must be an HTTPS URL.")
    is_github_release_asset = (
        parsed_url.hostname == "api.github.com"
        and re.fullmatch(r"/repos/[^/]+/[^/]+/releases/assets/\d+", parsed_url.path) is not None
    )
    if "2026-12-21" not in parsed_url.path and not is_github_release_asset:
        raise ProvisioningError("ACCESSBRIDGE_HRSA_ASSET_URL must identify the 2026-12-21 source version.")
    if asset_url.rstrip("/") == str(upstream_url).rstrip("/"):
        raise ProvisioningError("Use a fixed versioned asset URL, not the mutable HRSA source URL.")
    if is_github_release_asset and parsed_url.query:
        raise ProvisioningError("Keep ACCESSBRIDGE_GITHUB_TOKEN separate from the GitHub asset URL.")
    if is_github_release_asset and not github_token:
        raise ProvisioningError("ACCESSBRIDGE_GITHUB_TOKEN is required for a private GitHub release asset.")
    if (
        isinstance(expected_size, bool) or not isinstance(expected_size, int) or expected_size <= 0
        or isinstance(expected_records, bool) or not isinstance(expected_records, int) or expected_records < 0
        or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)
    ):
        raise ProvisioningError("The HRSA manifest has invalid size, record-count, or SHA-256 metadata.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    digest = hashlib.sha256()
    byte_count = 0
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix=f"{destination.name}.", suffix=".tmp", dir=destination.parent, delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            open_asset = opener or urlopen
            request: str | Request = asset_url
            if is_github_release_asset:
                request = Request(asset_url)
                request.add_unredirected_header("Authorization", f"Bearer {github_token}")
                request.add_unredirected_header("Accept", "application/octet-stream")
                request.add_unredirected_header("X-GitHub-Api-Version", "2026-03-10")
                request.add_unredirected_header("User-Agent", "AccessBridge-HRSA-provisioner")
            with open_asset(request, timeout=120) as response:
                while True:
                    chunk = response.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    byte_count += len(chunk)
                    if byte_count > expected_size:
                        raise ProvisioningError("The HRSA deployment asset has an incorrect file size.")
                    digest.update(chunk)
                    temp_file.write(chunk)
        if byte_count != expected_size:
            raise ProvisioningError("The HRSA deployment asset has an incorrect file size.")
        if digest.hexdigest() != expected_hash:
            raise ProvisioningError("The HRSA deployment asset SHA-256 does not match the manifest.")

        record_count, header_count = _csv_shape(temp_path)
        if record_count != expected_records:
            raise ProvisioningError("The HRSA deployment asset record count does not match the manifest.")
        if expected_columns is not None and header_count != expected_columns:
            raise ProvisioningError("The HRSA deployment asset header does not match the manifest.")

        os.replace(temp_path, destination)
        temp_path = None
        return {
            "bytes": byte_count,
            "sha256": digest.hexdigest(),
            "record_count": record_count,
        }
    except ProvisioningError:
        raise
    except HTTPError as exc:
        if is_github_release_asset and exc.code in {401, 403}:
            raise ProvisioningError(f"GitHub release asset authorization failed (HTTP {exc.code}).") from None
        raise ProvisioningError(f"The configured HRSA deployment asset is unavailable (HTTP {exc.code}).") from None
    except (OSError, URLError, TimeoutError, csv.Error, UnicodeError) as exc:
        raise ProvisioningError("The configured HRSA deployment asset is unavailable or invalid.") from None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _csv_shape(path: Path) -> tuple[int, int]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader, None)
        if not header:
            raise ProvisioningError("The HRSA deployment asset is not a valid CSV.")
        return sum(1 for _ in reader), len(header)


def main() -> int:
    input_dir = _input_directory()
    manifest_name = os.getenv("ACCESSBRIDGE_HRSA_MANIFEST", DEFAULT_MANIFEST)
    asset_url = os.getenv("ACCESSBRIDGE_HRSA_ASSET_URL", "")
    github_token = os.getenv("ACCESSBRIDGE_GITHUB_TOKEN")
    if not asset_url:
        print("HRSA provisioning failed: ACCESSBRIDGE_HRSA_ASSET_URL is not configured.", file=sys.stderr)
        return 1
    try:
        result = provision_hrsa_data(
            asset_url,
            input_dir / manifest_name,
            input_dir / CSV_FILENAME,
            github_token=github_token,
        )
    except ProvisioningError as exc:
        print(f"HRSA provisioning failed: {exc}", file=sys.stderr)
        return 1
    print(
        "HRSA deployment asset verified: "
        f"bytes={result['bytes']} records={result['record_count']} sha256={result['sha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

