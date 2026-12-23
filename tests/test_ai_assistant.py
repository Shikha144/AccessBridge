import asyncio
import csv
import hashlib
import json
import logging
import sys
from types import ModuleType, SimpleNamespace

import pytest

from fastapi.testclient import TestClient

from backend import assistant_service, gemini_provider, main, online_retrieval
from backend.assistant_service import ResearchData, execute_tool, retrieve_documentation


@pytest.fixture(autouse=True)
def disable_network_retrieval_by_default(monkeypatch):
    async def no_online(*args, **kwargs):
        return online_retrieval.RetrievalOutcome()

    monkeypatch.setattr(online_retrieval, "retrieve_online_evidence", no_online)


@pytest.mark.parametrize(
    ("provider", "key_name", "model_name"),
    [
        ("openai", "OPENAI_API_KEY", "OPENAI_MODEL"),
        ("gemini", "GEMINI_API_KEY", "GEMINI_MODEL"),
    ],
)
def test_provider_selection_uses_provider_configuration(monkeypatch, provider, key_name, model_name):
    monkeypatch.setenv("AI_PROVIDER", provider)
    monkeypatch.setenv(key_name, "provider-test-key")
    monkeypatch.setenv(model_name, "provider-test-model")

    selected, api_key, model, _ = assistant_service.configured_provider()

    assert (selected, api_key, model) == (provider, "provider-test-key", "provider-test-model")


def test_provider_selection_defaults_to_free_local_mode_and_rejects_unknown_provider(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    provider, api_key, model, _ = assistant_service.configured_provider()
    assert (provider, api_key, model) == ("local", None, "accessbridge-local-rules-v1")
    monkeypatch.setenv("AI_PROVIDER", "unsupported")
    with pytest.raises(RuntimeError, match="AI_PROVIDER must be 'local'"):
        assistant_service.configured_provider()


def sample_data() -> ResearchData:
    areas = {
        "43547": {
            "zcta5": "43547",
            "county_name": "Lucas County",
            "centroid_lat": 41.55,
            "centroid_lon": -83.62,
            "poverty_rate_pct": 20.0,
            "median_household_income_usd": None,
            "social_disadvantage_score": 90.0,
            "nearest_hrsa_center_km": 14.0,
            "healthcare_access_barrier_score": 80.0,
            "exploratory_composite_score": None,
            "foodinsecu_pct": 18.0,
        },
        "43620": {
            "zcta5": "43620",
            "county_name": "Lucas County",
            "centroid_lat": 41.65,
            "centroid_lon": -83.55,
            "poverty_rate_pct": 8.0,
            "median_household_income_usd": 50000,
            "social_disadvantage_score": 30.0,
            "nearest_hrsa_center_km": 2.0,
            "healthcare_access_barrier_score": 15.0,
            "exploratory_composite_score": 20.0,
            "foodinsecu_pct": 7.0,
        },
    }
    return ResearchData(
        areas=areas,
        manifest={
            "study": {"county_fips": "39095"},
            "sources": {
                "hrsa_health_centers": {
                    "url": "https://data.hrsa.gov/example.csv",
                    "source": "HRSA Health Center data",
                }
            },
        },
        engine_v2_rows={
            "43547": {
                "network_nearest_facility_id": "BPS-1",
                "network_nearest_facility_location_type": "Permanent",
                "network_path_distance_m": 12000.0,
                "straight_line_distance_to_selected_facility_m": 9000.0,
            },
        },
        engine_v3_rows={
            "43547": {
                "nearest_facility_id": "BPS-1",
                "nearest_facility_class": "Permanent",
                "nearest_network_path_distance_m": 12000.0,
                "cumulative_facility_opportunities_within_m": {"5000": 0, "10000": 0},
                "hansen_count_potential_by_decay_scale_m": {"5000": 0.4},
            },
        },
        facilities=[
            {
                "facility_id": "BPS-1",
                "site_name": "Lucas Community Health",
                "location_type": "Permanent",
                "location_setting": "Freestanding",
                "address": "10 Main St",
                "city": "Toledo",
                "state": "OH",
                "latitude": 41.55,
                "longitude": -83.62,
            },
        ],
        facility_provenance={
            "source_url": "https://data.hrsa.gov/example.csv",
            "vintage_label": "HRSA source retrieved 2026-12-15",
        },
    )


def test_zcta_tool_returns_real_indicators_and_network_results():
    result, source_names = execute_tool(sample_data(), "get_zcta_indicators", {"zcta5": "43547"})

    assert result["found"] is True
    assert result["indicators"]["poverty_rate_pct"]["value"] == 20.0
    assert result["indicators"]["median_household_income_usd"]["value"] is None
    assert result["accessibility_measures"]["engine_v2"]["network_path_distance_m"] == 12000.0
    assert source_names == ["metrics", "manifest", "engine_v2", "engine_v3"]


def test_documentation_retrieval_returns_deterministic_source_passages(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "methodology.md").write_text(
        "## Composite\nThe exploratory composite uses midrank percentiles and equal domain weights.\n",
        encoding="utf-8",
    )

    results = retrieve_documentation("composite midrank percentiles", tmp_path)

    assert results
    assert results[0]["source"] == "docs/methodology.md"
    assert "midrank percentiles" in results[0]["excerpt"]
    assert retrieve_documentation("composite midrank percentiles", tmp_path) == results


@pytest.mark.parametrize("question", [
    "WHAT IS A ZCTA?",
    "What data sources and vintages are used?",
    "Explain Engine V2 and V3",
    "How does Haversine distance differ from road network distance?",
])
def test_faq_matches_normalized_questions_and_aliases(question):
    assert assistant_service._match_faq(question) is not None


def test_faq_rejects_weak_keyword_match():
    assert assistant_service._match_faq("Tell me about data") is None


def test_faq_rejects_unrelated_question_containing_a_faq_phrase():
    assert assistant_service._match_faq("What is Engine v2 and how do I cook pasta?") is None


def test_faq_exact_normalized_alias_still_matches():
    assert assistant_service._match_faq("WHAT IS A ZCTA?") == next(
        entry for entry in assistant_service._FAQ_ENTRIES if "what is a zcta" in entry["aliases"]
    )


def test_faq_answer_has_retrieved_source_references():
    entry = assistant_service._match_faq("What data sources and vintages are used?")

    result = assistant_service._local_faq_answer(entry)

    assert result is not None
    assert result["documented_evidence"]
    assert result["source_references"]
    assert all(reference["path"] for reference in result["source_references"])
    assert result["computed_results"] == []
    assert "locally generated FAQ" in result["ai_interpretation"]


def test_faq_rejects_irrelevant_documentation_passages(monkeypatch):
    monkeypatch.setattr(assistant_service, "retrieve_documentation", lambda *args, **kwargs: [
        {"source": "docs/methodology.md", "excerpt": "Unrelated text about gardening and cooking."},
    ])
    entry = assistant_service._match_faq("What data sources and vintages are used?")

    assert assistant_service._local_faq_answer(entry) is None


def test_faq_accepts_relevant_passage_with_evidence_anchor(monkeypatch):
    monkeypatch.setattr(assistant_service, "retrieve_documentation", lambda *args, **kwargs: [
        {
            "source": "docs/methodology.md",
            "excerpt": "CDC PLACES 2025 estimates are based on 2023 BRFSS data. ACS 2023 five-year estimates cover 2019–2023.",
        },
    ])
    entry = assistant_service._match_faq("What data sources and vintages are used?")

    assert assistant_service._local_faq_answer(entry) is not None


def test_faq_does_not_combine_evidence_anchors_across_passages(monkeypatch):
    monkeypatch.setattr(assistant_service, "retrieve_documentation", lambda *args, **kwargs: [
        {"source": "docs/one.md", "excerpt": "CDC PLACES provides estimates."},
        {"source": "docs/two.md", "excerpt": "2025 ACS five-year estimates and HRSA sites."},
    ])
    entry = assistant_service._match_faq("What data sources and vintages are used?")

    assert assistant_service._local_faq_answer(entry) is None


def test_matched_faq_returns_locally_without_invoking_provider(monkeypatch):
    def provider_must_not_be_called():
        raise AssertionError("FAQ should return before provider configuration")

    monkeypatch.setattr(assistant_service, "configured_provider", provider_must_not_be_called)

    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "Do facility records establish service availability?", [],
    ))

    assert "No." in result["explanation"]
    assert result["source_references"]
    assert result["computed_results"] == []


def test_faq_with_insufficient_documentation_falls_through_to_provider(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(assistant_service, "retrieve_documentation", lambda *args, **kwargs: [
        {"source": "docs/methodology.md", "excerpt": "Unrelated text about gardening and cooking."},
    ])
    calls = []

    async def provider_fallback(*args, **kwargs):
        calls.append(True)
        raise assistant_service.AssistantProviderError("Fallback invoked after insufficient FAQ evidence.", 502)

    monkeypatch.setattr(assistant_service, "_openai_completion", provider_fallback)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "What data sources and vintages are used?", [],
    ))

    assert calls == [True]
    assert result["answer_mode"] == "insufficient"
    assert "Optional AI synthesis was unavailable" in result["retrieval_notice"]


def test_compare_and_rank_tools_keep_missing_data_explicit():
    data = sample_data()
    compared, _ = execute_tool(data, "compare_zctas", {"zcta5s": ["43547", "43620"]})
    ranking, _ = execute_tool(
        data,
        "identify_areas",
        {"indicator": "poverty_rate_pct", "limit": 2},
    )

    assert [row["zcta5"] for row in compared["areas"]] == ["43547", "43620"]
    assert compared["areas"][0]["indicators"]["median_household_income_usd"]["value"] is None
    assert ranking["areas"] == [
        {"zcta5": "43547", "value": 20.0},
        {"zcta5": "43620", "value": 8.0},
    ]


def test_nearby_facilities_uses_site_coordinates_and_cites_source():
    result, source_names = execute_tool(
        sample_data(),
        "get_nearby_facilities",
        {"zcta5": "43547", "radius_km": 10, "limit": 5},
    )

    assert result["site_metadata_available"] is True
    assert result["facilities"][0]["facility_id"] == "BPS-1"
    assert result["facilities"][0]["straight_line_distance_km"] == 0
    assert "hrsa" in source_names


def test_nearby_facilities_falls_back_to_published_network_result():
    data = sample_data()
    data = ResearchData(
        areas=data.areas,
        manifest=data.manifest,
        engine_v2_rows=data.engine_v2_rows,
        engine_v3_rows=data.engine_v3_rows,
        facilities=None,
        facility_provenance=None,
    )

    result, source_names = execute_tool(
        data,
        "get_nearby_facilities",
        {"zcta5": "43547", "radius_km": 25, "limit": 5},
    )

    assert result["site_metadata_available"] is False
    assert result["facilities"][0]["facility_id"] == "BPS-1"
    assert result["facilities"][0]["network_path_distance_m"] == 12000.0
    assert "engine_v2" in source_names


def test_unknown_zcta_is_returned_as_missing_not_zero():
    result, _ = execute_tool(sample_data(), "get_zcta_indicators", {"zcta5": "99999"})
    assert result == {
        "found": False,
        "zcta5": "99999",
        "message": "ZCTA is not in this Lucas County study bundle.",
    }


def _write_hrsa_fixture(input_dir, rows):
    input_dir.mkdir(parents=True, exist_ok=True)
    csv_path = input_dir / "Health_Center_Service_Delivery_and_LookAlike_Sites.csv"
    fields = list(assistant_service._FACILITY_COLUMNS.values())
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    raw = csv_path.read_bytes()
    manifest = {
        "vintage_label": "Test HRSA vintage 2026-12-21",
        "source": {
            "url": "https://data.hrsa.gov/test.csv",
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "record_count": len(rows),
            "retrieved_date": "2026-12-21",
        },
        "selection": {"counts": {"lucas_county_fqhc_service_sites_with_valid_coordinates": 1}},
    }
    (input_dir / "test_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return csv_path


def _hrsa_row(**changes):
    row = {column: "" for column in assistant_service._FACILITY_COLUMNS.values()}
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
    row.update(changes)
    return row


def test_hrsa_loader_validates_size_checksum_selection_coordinates_and_vintage(tmp_path):
    rows = [
        _hrsa_row(),
        _hrsa_row(**{"BPHC Assigned Number": "OUTSIDE", "State and County Federal Information Processing Standard Code": "39099"}),
        _hrsa_row(**{"BPHC Assigned Number": "BAD-COORD", "Geocoding Artifact Address Primary Y Coordinate": "91"}),
    ]
    _write_hrsa_fixture(tmp_path, rows)

    facilities, provenance = assistant_service._load_facilities(tmp_path, "test_manifest.json")

    assert [facility["facility_id"] for facility in facilities] == ["BPHC-1"]
    assert provenance["vintage_label"] == "Test HRSA vintage 2026-12-21"
    assert provenance["retrieved_date"] == "2026-12-21"
    assert provenance["source_record_count"] == 3


def test_backend_hrsa_manifest_is_complete_and_vintage_specific():
    manifest_path = (
        assistant_service.ROOT
        / "research/network_accessibility_prototype/inputs/lucas_county/hrsa_source_manifest_backend_2026-12-21.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source = manifest["source"]
    counts = manifest["selection"]["counts"]

    assert source["url"].startswith("https://data.hrsa.gov/")
    assert source["retrieved_date"] == "2026-12-21"
    assert source["bytes"] == 13_209_510
    assert len(source["sha256"]) == 64
    assert source["record_count"] == 18_469 == counts["source_records"]
    assert counts["lucas_county_fqhc_service_sites_with_valid_coordinates"] == 41
    assert sum(manifest["selection"]["lucas_county_selected_location_type_counts"].values()) == 41
    assert "distinct from the December 15 prototype" in manifest["vintage_label"]
    assert manifest["historical_sources"]["november_11_frozen_snapshot_sha256"] == (
        "142e198931ff3f23802ddba071eda45abb10778af115d0c7c6841210d9f99f37"
    )


@pytest.mark.parametrize("missing", ["csv", "manifest"])
def test_hrsa_loader_rejects_missing_csv_or_manifest(tmp_path, missing):
    csv_path = _write_hrsa_fixture(tmp_path, [_hrsa_row()])
    if missing == "csv":
        csv_path.unlink()
    else:
        (tmp_path / "test_manifest.json").unlink()

    with pytest.raises(assistant_service.ResearchDataError, match="must both be available"):
        assistant_service._load_facilities(tmp_path, "test_manifest.json")


def test_hrsa_loader_rejects_checksum_mismatch(tmp_path):
    csv_path = _write_hrsa_fixture(tmp_path, [_hrsa_row()])
    manifest_path = tmp_path / "test_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["source"]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(assistant_service.ResearchDataError, match="does not match its provenance manifest"):
        assistant_service._load_facilities(tmp_path, "test_manifest.json")


def test_hrsa_loader_rejects_file_size_mismatch(tmp_path):
    _write_hrsa_fixture(tmp_path, [_hrsa_row()])
    manifest_path = tmp_path / "test_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["source"]["bytes"] += 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(assistant_service.ResearchDataError, match="does not match its provenance manifest"):
        assistant_service._load_facilities(tmp_path, "test_manifest.json")


def test_hrsa_loader_rejects_selection_count_mismatch(tmp_path):
    _write_hrsa_fixture(tmp_path, [_hrsa_row()])
    manifest_path = tmp_path / "test_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["selection"]["counts"]["lucas_county_fqhc_service_sites_with_valid_coordinates"] = 2
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(assistant_service.ResearchDataError, match="selection mismatch: expected 2, found 1"):
        assistant_service._load_facilities(tmp_path, "test_manifest.json")


def test_health_reports_loaded_facility_source_provenance(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    data = sample_data()
    data.facility_provenance.update({
        "vintage_label": "Backend HRSA source 2026-12-21",
        "retrieved_date": "2026-12-21",
        "source_record_count": 18469,
        "manifest_name": "hrsa_source_manifest_backend_2026-12-21.json",
    })
    monkeypatch.setattr(main, "research_data", lambda: data)

    result = main.health()

    assert result["facility_source_available"] is True
    assert result["facility_source_vintage"] == "Backend HRSA source 2026-12-21"
    assert result["facility_source_retrieved_date"] == "2026-12-21"
    assert result["facility_source_record_count"] == 18469
    assert result["facility_source_manifest"] == "hrsa_source_manifest_backend_2026-12-21.json"


def test_answer_requires_tool_output_and_returns_structured_evidence(monkeypatch):
    data = sample_data()
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    responses = iter([
        {
            "tool_calls": [{
                "id": "call-1",
                "function": {
                    "name": "get_zcta_indicators",
                    "arguments": '{"zcta5":"43547"}',
                },
            }],
            "content": None,
        },
        {"tool_calls": [], "content": "ZCTA 43547 has a 20% poverty estimate in the available bundle."},
    ])

    async def fake_completion(*args, **kwargs):
        return next(responses)

    monkeypatch.setattr(assistant_service, "_openai_completion", fake_completion)
    result = asyncio.run(assistant_service.answer_question(data, "What is poverty in 43547?", []))

    assert result["explanation"].startswith("ZCTA 43547")
    assert result["computed_results"][0]["data"]["indicators"]["poverty_rate_pct"]["value"] == 20.0
    assert result["zcta_ids"] == ["43547"]
    assert "BPS-1" in result["facility_ids"]
    assert result["source_references"]
    assert result["computed_results"][0]["tool"] == "get_zcta_indicators"
    assert result["ai_interpretation"] == result["explanation"]
    assert isinstance(result["documented_evidence"], list)
    assert "not individual healthcare access" in result["disclaimer"]


def test_comparative_answer_uses_computed_values_and_cited_methodology(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    responses = iter([
        {"tool_calls": [{"id": "compare-1", "function": {"name": "compare_zctas", "arguments": '{"zcta5s":["43547","43620"]}'}}], "content": None},
        {"tool_calls": [], "content": "The computed comparison reports higher poverty and access-barrier scores for ZCTA 43547. The composite is a descriptive equal-weighted domain mean."},
    ])

    async def fake_completion(*args, **kwargs):
        return next(responses)

    monkeypatch.setattr(assistant_service, "_openai_completion", fake_completion)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "Compare exploratory composite scores and poverty indicators for ZCTA 43547 versus 43620 methodology", [],
    ))

    comparison = result["computed_results"][0]
    assert comparison["tool"] == "compare_zctas"
    assert [area["zcta5"] for area in comparison["data"]["areas"]] == ["43547", "43620"]
    assert comparison["data"]["areas"][0]["indicators"]["poverty_rate_pct"]["value"] == 20.0
    assert [area["indicators"]["healthcare_access_barrier_score"]["value"] for area in comparison["data"]["areas"]] == [80.0, 15.0]
    assert any(item["source"] == "docs/methodology.md" for item in result["documented_evidence"])
    assert any(item.get("path") == "docs/methodology.md" for item in result["source_references"])


def test_zcta_measure_question_is_answered_from_local_evidence_without_provider(monkeypatch):
    data = sample_data()
    data.manifest["sources"]["acs_values"] = {
        "responses": [
            {"zcta5": "43412", "url": "https://api.census.gov/acs?for=zcta:43412"},
            {"zcta5": "43547", "url": "https://api.census.gov/acs?for=zcta:43547"},
        ],
    }
    monkeypatch.setattr(
        assistant_service, "configured_provider",
        lambda: (_ for _ in ()).throw(AssertionError("Provider must not be configured for a local answer.")),
    )

    result = asyncio.run(assistant_service.answer_question(
        data, "What healthcare access measures are available for ZCTA 43547?", [],
    ))

    assert result["computed_results"][0]["tool"] == "get_zcta_indicators"
    assert result["computed_results"][0]["data"]["indicators"]["nearest_hrsa_center_km"]["value"] == 14.0
    assert result["computed_results"][0]["data"]["indicators"]["healthcare_access_barrier_score"]["value"] == 80.0
    assert "Engine v2 directed network path distance: 12,000.000 m" in result["explanation"]
    assert result["documented_evidence"]
    assert any(source.get("path") == "docs/validation.md" for source in result["source_references"])
    acs_source = next(source for source in result["source_references"] if "api.census.gov" in source.get("url", ""))
    assert "43547" in acs_source["url"]
    assert "43412" not in acs_source["url"]
    assert "deterministically" in result["ai_interpretation"]
    assert result["ai_interpretation"] != result["explanation"]


def test_two_zcta_comparison_uses_local_compare_tool_without_provider(monkeypatch):
    monkeypatch.setattr(
        assistant_service, "configured_provider",
        lambda: (_ for _ in ()).throw(AssertionError("Provider must not be configured for a local comparison.")),
    )

    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "Compare ZCTA 43547 and 43620 for healthcare access.", [],
    ))

    computed = result["computed_results"][0]
    assert computed["tool"] == "compare_zctas"
    assert computed["arguments"]["zcta5s"] == ["43547", "43620"]
    assert [area["zcta5"] for area in computed["data"]["areas"]] == ["43547", "43620"]
    assert "ZCTA 43547" in result["explanation"] and "ZCTA 43620" in result["explanation"]
    assert result["documented_evidence"]
    assert result["ai_interpretation"].startswith("Not applicable;")


def test_nearby_facility_question_uses_local_facility_tool_without_provider(monkeypatch):
    monkeypatch.setattr(
        assistant_service, "configured_provider",
        lambda: (_ for _ in ()).throw(AssertionError("Provider must not be configured for a local facility lookup.")),
    )

    data = sample_data()
    data.facility_provenance.update({
        "vintage_label": "Backend HRSA source 2026-12-21",
        "manifest_name": "hrsa_source_manifest_backend_2026-12-21.json",
    })
    result = asyncio.run(assistant_service.answer_question(data, "Show nearby HRSA facilities for ZCTA 43547.", []))

    computed = result["computed_results"][0]
    assert computed["tool"] == "get_nearby_facilities"
    assert computed["data"]["site_metadata_available"] is True
    assert computed["data"]["facility_source_vintage"] == "Backend HRSA source 2026-12-21"
    hrsa_reference = next(reference for reference in result["source_references"] if "hrsa_source_manifest_backend_2026-12-21.json" in reference.get("path", ""))
    assert "Backend HRSA source 2026-12-21" in hrsa_reference["label"]
    assert computed["data"]["facilities"][0]["facility_id"] == "BPS-1"
    assert computed["data"]["facilities"][0]["straight_line_distance_km"] == 0
    assert "BPS-1" in result["explanation"]
    assert result["documented_evidence"]


def test_network_distance_question_uses_local_facility_data_without_provider(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "What is the network distance to a facility for ZCTA 43547?", [],
    ))
    assert result["computed_results"][0]["tool"] == "get_nearby_facilities"
    assert result["zcta_ids"] == ["43547"]
    assert result["source_references"]


@pytest.mark.parametrize("question", [
    "What are the research objectives?",
    "What is the geographic scope?",
    "What healthcare accessibility indicators are available?",
    "What are Engine v2 and Engine v3?",
    "What spatial statistics and analytical methods are used?",
    "What data sources and vintages are used?",
    "What are the research limitations?",
    "Do facility records establish service availability?",
    "What is the difference between Haversine and road network distance?",
])
def test_documented_query_categories_answer_locally_without_provider(monkeypatch, question):
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    result = asyncio.run(assistant_service.answer_question(sample_data(), question, []))
    assert result["documented_evidence"]
    assert result["source_references"]
    assert result["ai_interpretation"].startswith("Not applicable;")


def test_highest_food_insecurity_ranking_is_computed_locally(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "Which ZCTAs have the highest food insecurity?", [],
    ))
    assert result["computed_results"][0]["tool"] == "identify_areas"
    assert result["computed_results"][0]["data"]["areas"][0] == {"zcta5": "43547", "value": 18.0}
    assert "food insecurity" in result["explanation"].lower()
    assert result["source_references"]


def test_highest_and_lowest_access_areas_use_actual_scores(monkeypatch):
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "Show the highest and lowest healthcare access areas.", [],
    ))
    rankings = result["computed_results"]
    assert len(rankings) == 2
    assert rankings[0]["data"]["direction"] == "ascending"
    assert rankings[0]["data"]["areas"][0] == {"zcta5": "43620", "value": 15.0}
    assert rankings[1]["data"]["direction"] == "descending"
    assert rankings[1]["data"]["areas"][0] == {"zcta5": "43547", "value": 80.0}


def test_evidence_sufficiency_distinguishes_current_data_missing_measure_and_local_support():
    supported = assistant_service._local_zcta_measures_answer(sample_data(), "43547")
    current = assistant_service.assess_evidence_sufficiency(
        "What are the current healthcare access measures available for ZCTA 43547?", supported,
    )
    missing = assistant_service.assess_evidence_sufficiency(
        "What is the food insecurity measure for ZCTA 43547?",
        {**supported, "computed_results": [{"data": {"indicators": {"foodinsecu_pct": {"value": None}}}}]},
    )
    sufficient = assistant_service.assess_evidence_sufficiency("What are the research limitations?", {
        "computed_results": [], "documented_evidence": [{"excerpt": "descriptive limitations"}],
    })

    assert current.status == "external_required"
    assert missing.status == "local_partial"
    assert sufficient.status == "local_sufficient"


def test_locally_sufficient_question_never_calls_online_retrieval(monkeypatch):
    async def unexpected_online(*args, **kwargs):
        raise AssertionError("Sufficient local questions must not make online requests.")

    monkeypatch.setattr(online_retrieval, "retrieve_online_evidence", unexpected_online)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "What healthcare access measures are available for ZCTA 43547?", [],
    ))

    assert result["answer_mode"] == "local"
    assert result["computed_results"][0]["tool"] == "get_zcta_indicators"
    assert result.get("retrieval_notice") is None


def test_current_question_combines_local_and_external_evidence(monkeypatch):
    external = {
        "origin": "external", "source": "CDC PLACES 2025", "excerpt": "CDC estimate for ZCTA 43547.",
        "publisher": "Centers for Disease Control and Prevention", "source_url": "https://data.cdc.gov/resource/qnzd-25i4.json",
        "published_date": None, "retrieved_at": "2026-12-22T12:00:00Z", "dataset_vintage": "2025 release",
        "limitations": "Model-based external estimate.",
    }

    async def fake_online(*args, **kwargs):
        return online_retrieval.RetrievalOutcome(evidence=[external], attempted_sources=["cdc_places"])

    monkeypatch.setattr(online_retrieval, "retrieve_online_evidence", fake_online)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "What are the current healthcare access measures available for ZCTA 43547?", [],
    ))

    assert result["answer_mode"] == "combined"
    assert result["computed_results"][0]["tool"] == "get_zcta_indicators"
    assert result["documented_evidence"][-1]["origin"] == "external"
    assert result["documented_evidence"][-1]["url"] == external["source_url"]
    assert result["documented_evidence"][-1]["retrieved_at"] == external["retrieved_at"]
    assert "source_url" not in result["documented_evidence"][-1]
    assert any(reference.get("url") == external["source_url"] for reference in result["source_references"])


def test_external_failure_keeps_supported_local_answer_and_notice(monkeypatch):
    async def unavailable(*args, **kwargs):
        return online_retrieval.RetrievalOutcome(
            attempted_sources=["cdc_places"], failures=["cdc_places retrieval timed out."],
        )

    monkeypatch.setattr(online_retrieval, "retrieve_online_evidence", unavailable)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "What are the current healthcare access measures available for ZCTA 43547?", [],
    ))

    assert result["answer_mode"] == "local"
    assert result["computed_results"]
    assert "timed out" in result["retrieval_notice"]


def test_optional_provider_failure_returns_retrieved_evidence(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    async def provider_unavailable(*args, **kwargs):
        raise assistant_service.AssistantProviderError("safe provider error", 502)

    monkeypatch.setattr(assistant_service, "_openai_completion", provider_unavailable)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "What recent peer-reviewed healthcare access research is relevant?", [],
    ))

    assert result["answer_mode"] == "insufficient"
    assert result["documented_evidence"]
    assert result["source_references"]
    assert "Optional AI synthesis was unavailable" in result["retrieval_notice"]
    assert "safe provider error" not in result["explanation"]


def test_unsupported_question_returns_evidence_insufficient_locally_without_keys(monkeypatch):
    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    response = TestClient(main.app).post(
        "/api/assistant/query",
        json={"query": "What will federal healthcare policy require in 2030?", "zcta_ids": ["43547"]},
    )
    assert response.status_code == 200
    body = response.json()
    assert "could not establish" in body["explanation"]
    assert body["computed_results"] == []
    assert body["source_references"] == []
    assert body["zcta_ids"] == ["43547"]


def test_health_reports_local_assistant_configured_without_api_key(monkeypatch):
    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    response = TestClient(main.app).get("/api/assistant/health")
    assert response.status_code == 200
    assert response.json()["provider"] == "local"
    assert response.json()["model_configured"] is False
    assert response.json()["status"] == "ok"


def test_unsupported_question_keeps_configured_ai_fallback(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    calls = []

    async def fake_gemini_completion(*args, **kwargs):
        calls.append(True)
        raise assistant_service.AssistantProviderError("Fallback invoked for unsupported question.", 502)

    monkeypatch.setattr(assistant_service, "_gemini_completion", fake_gemini_completion)
    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "What will federal healthcare policy require in 2030?", [],
    ))

    assert calls == [True]
    assert result["answer_mode"] == "insufficient"
    assert result["computed_results"] == []
    assert "Optional AI synthesis was unavailable" in result["retrieval_notice"]


def test_api_preserves_local_evidence_when_provider_fails(monkeypatch):
    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")

    async def unavailable(*args, **kwargs):
        raise RuntimeError("Provider rejected credential test-key. Please try again.")

    monkeypatch.setattr(assistant_service, "_openai_completion", unavailable)
    response = TestClient(main.app).post(
        "/api/assistant/query",
        json={"query": "What recent peer-reviewed community healthcare research is relevant?"},
    )

    assert response.status_code == 200
    assert response.json()["answer_mode"] == "insufficient"
    assert response.json()["documented_evidence"]
    assert response.json()["retrieval_notice"]
    assert "test-key" not in response.text


def test_gemini_answer_reuses_data_tools_and_returns_structured_evidence(monkeypatch):
    data = sample_data()
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    calls = []
    responses = iter([
        {
            "tool_calls": [{
                "id": "gemini-call-1",
                "function": {
                    "name": "get_zcta_indicators",
                    "arguments": '{"zcta5":"43547"}',
                },
            }],
            "content": None,
        },
        {"tool_calls": [], "content": "The published bundle reports a 20% poverty estimate."},
    ])

    async def fake_gemini_completion(api_key, model, messages, tool_choice):
        calls.append((api_key, model, tool_choice, len(messages)))
        return next(responses)

    monkeypatch.setattr(assistant_service, "_gemini_completion", fake_gemini_completion)
    result = asyncio.run(assistant_service.answer_question(data, "What is poverty in 43547?", []))

    assert result["explanation"] == "The published bundle reports a 20% poverty estimate."
    assert result["computed_results"][0]["tool"] == "get_zcta_indicators"
    assert result["computed_results"][0]["data"]["indicators"]["poverty_rate_pct"]["value"] == 20.0
    assert result["zcta_ids"] == ["43547"]
    assert calls == [
        ("gemini-test-key", "gemini-test-model", "required", 2),
        ("gemini-test-key", "gemini-test-model", "auto", 4),
    ]


def test_gemini_provider_failure_is_distinct_and_does_not_expose_key(monkeypatch):
    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")

    async def unavailable(*args, **kwargs):
        raise assistant_service.AssistantProviderError(
            "Gemini authentication failed. Check GEMINI_API_KEY on the backend.", 503,
        )

    monkeypatch.setattr(assistant_service, "_gemini_completion", unavailable)
    response = TestClient(main.app).post(
        "/api/assistant/query", json={"query": "Explain healthcare access."},
    )

    assert response.status_code == 200
    assert response.json()["answer_mode"] == "insufficient"
    assert "Optional AI synthesis was unavailable" in response.json()["retrieval_notice"]
    assert "gemini-secret" not in response.text


def test_gemini_api_error_logs_sanitized_details_and_keeps_generic_response(monkeypatch, caplog):
    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret-key")
    sensitive_query = "private patient note 98765"

    class FakeAPIError(Exception):
        code = 400

        def __init__(self):
            self.message = f"Invalid argument for {sensitive_query}; credential=upstream-secret"
            super().__init__(self.message)

    class FakePart:
        def __init__(self, text=None, **kwargs):
            self.text = text

        @classmethod
        def from_function_call(cls, **kwargs):
            return cls()

        @classmethod
        def from_function_response(cls, **kwargs):
            return cls()

    class FakeContent:
        def __init__(self, role, parts):
            self.role = role
            self.parts = parts

    class FakeModels:
        async def generate_content(self, **kwargs):
            raise FakeAPIError()

    class FakeClient:
        def __init__(self, *, api_key):
            self.aio = self
            self.models = FakeModels()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    sdk_types = ModuleType("google.genai.types")
    sdk_types.Content = FakeContent
    sdk_types.Part = FakePart
    sdk_types.FunctionDeclaration = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_types.Tool = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_types.ToolConfig = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_types.FunctionCallingConfig = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_types.GenerateContentConfig = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_errors = ModuleType("google.genai.errors")
    sdk_errors.APIError = FakeAPIError
    genai_module = ModuleType("google.genai")
    genai_module.Client = FakeClient
    genai_module.errors = sdk_errors
    genai_module.types = sdk_types
    google_module = ModuleType("google")
    google_module.genai = genai_module
    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setitem(sys.modules, "google.genai", genai_module)
    monkeypatch.setitem(sys.modules, "google.genai.errors", sdk_errors)
    monkeypatch.setitem(sys.modules, "google.genai.types", sdk_types)

    with caplog.at_level(logging.WARNING, logger="uvicorn.error"):
        response = TestClient(main.app).post(
            "/api/assistant/query", json={"query": sensitive_query},
        )

    assert response.status_code == 200
    assert response.json()["answer_mode"] == "insufficient"
    assert "Gemini rejected the request" in response.json()["retrieval_notice"]
    assert "FakeAPIError" in caplog.text
    assert "http_status=400" in caplog.text
    assert "Invalid argument" in caplog.text
    assert "gemini-secret-key" not in caplog.text
    assert "upstream-secret" not in caplog.text
    assert sensitive_query not in caplog.text


def test_gemini_adapter_maps_tool_calls_and_tool_responses_without_network(monkeypatch):
    from google import genai
    from google.genai import types

    captured = {}

    class FakeModels:
        async def generate_content(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[
                types.Part.from_function_call(name="get_zcta_indicators", args={"zcta5": "43547"}),
            ]))])

    class FakeClient:
        def __init__(self, *, api_key):
            captured["api_key"] = api_key
            self.aio = self
            self.models = FakeModels()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(genai, "Client", FakeClient)
    messages = [
        {"role": "system", "content": "Use evidence."},
        {"role": "user", "content": "Find ZCTA 43547."},
        {"role": "assistant", "content": None, "tool_calls": [{
            "id": "call-1",
            "function": {"name": "get_zcta_indicators", "arguments": '{"zcta5":"43547"}'},
        }]},
        {"role": "tool", "tool_call_id": "call-1", "content": '{"found":true,"zcta5":"43547"}'},
    ]

    result = asyncio.run(gemini_provider.generate(
        "gemini-test-key", "gemini-test-model", messages,
        assistant_service._TOOL_DEFINITIONS, "required",
    ))

    assert result["tool_calls"][0]["function"] == {
        "name": "get_zcta_indicators",
        "arguments": '{"zcta5": "43547"}',
    }
    assert captured["api_key"] == "gemini-test-key"
    assert captured["model"] == "gemini-test-model"
    assert captured["config"].tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.ANY
    assert captured["contents"][1].parts[0].function_call.name == "get_zcta_indicators"
    assert captured["contents"][2].parts[0].function_response.response == {"found": True, "zcta5": "43547"}


def test_gemini_thought_signatures_survive_multiple_tool_results(monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    signatures = [b"signature-one", b"signature-two"]
    response_parts = []

    class FakePart:
        def __init__(self, text=None, function_call=None, function_response=None, thought_signature=None):
            self.text = text
            self.function_call = function_call
            self.function_response = function_response
            self.thought_signature = thought_signature

        @classmethod
        def from_function_call(cls, name, args):
            part = cls(function_call=SimpleNamespace(name=name, args=args))
            part.thought_signature = signatures[len(response_parts)]
            response_parts.append(part)
            return part

        @classmethod
        def from_function_response(cls, name, response):
            return cls(function_response=SimpleNamespace(name=name, response=response))

    class FakeContent:
        def __init__(self, role, parts):
            self.role = role
            self.parts = parts

    class FakeModels:
        def __init__(self):
            self.calls = []

        async def generate_content(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                self.model_content = FakeContent("model", [
                    FakePart.from_function_call("get_zcta_indicators", {"zcta5": "43547"}),
                    FakePart.from_function_call("get_zcta_indicators", {"zcta5": "43620"}),
                ])
                return SimpleNamespace(candidates=[SimpleNamespace(content=self.model_content)])
            return SimpleNamespace(candidates=[SimpleNamespace(content=FakeContent(
                "model", [FakePart(text="The areas have different computed results.")],
            ))])

    models = FakeModels()

    class FakeClient:
        def __init__(self, *, api_key):
            self.aio = self
            self.models = models

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    sdk_types = ModuleType("google.genai.types")
    sdk_types.Content = FakeContent
    sdk_types.Part = FakePart
    sdk_types.FunctionDeclaration = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_types.Tool = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_types.ToolConfig = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_types.FunctionCallingConfig = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_types.GenerateContentConfig = lambda **kwargs: SimpleNamespace(**kwargs)
    sdk_errors = ModuleType("google.genai.errors")
    sdk_errors.APIError = type("APIError", (Exception,), {})
    genai_module = ModuleType("google.genai")
    genai_module.Client = FakeClient
    genai_module.errors = sdk_errors
    genai_module.types = sdk_types
    google_module = ModuleType("google")
    google_module.genai = genai_module
    monkeypatch.setitem(sys.modules, "google", google_module)
    monkeypatch.setitem(sys.modules, "google.genai", genai_module)
    monkeypatch.setitem(sys.modules, "google.genai.errors", sdk_errors)
    monkeypatch.setitem(sys.modules, "google.genai.types", sdk_types)

    result = asyncio.run(assistant_service.answer_question(
        sample_data(), "Can you explain the indicators for ZCTA 43547 and ZCTA 43620?", [],
    ))

    next_contents = models.calls[1]["contents"]
    assert next_contents[1] is models.model_content
    assert next_contents[1].parts == response_parts
    assert all(next_contents[1].parts[i] is response_parts[i] for i in range(2))
    assert [part.thought_signature for part in next_contents[1].parts] == signatures
    assert [content.parts[0].function_response.name for content in next_contents[2:]] == [
        "get_zcta_indicators", "get_zcta_indicators",
    ]
    assert len(result["computed_results"]) == 2
    assert "_gemini_model_content" not in result


@pytest.mark.parametrize(
    ("code", "message", "expected_status", "expected_text"),
    [
        (401, "invalid key=gemini-secret", 503, "authentication failed"),
        (429, "RESOURCE_EXHAUSTED: quota exceeded", 503, "quota or billing"),
        (429, "too many requests gemini-secret", 429, "rate limited"),
    ],
)
def test_gemini_provider_errors_are_distinct_and_redacted(
    monkeypatch, code, message, expected_status, expected_text,
):
    from google import genai
    from google.genai import errors

    class FakeModels:
        async def generate_content(self, **kwargs):
            raise errors.APIError(code=code, response_json={"error": {"message": message}})

    class FakeClient:
        def __init__(self, *, api_key):
            self.aio = self
            self.models = FakeModels()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(genai, "Client", FakeClient)
    with pytest.raises(gemini_provider.GeminiProviderError) as raised:
        asyncio.run(gemini_provider.generate(
            "gemini-secret", "gemini-test-model", [{"role": "user", "content": "Question"}],
            assistant_service._TOOL_DEFINITIONS, "required",
        ))

    assert raised.value.status_code == expected_status
    assert expected_text in str(raised.value)
    assert "gemini-secret" not in str(raised.value)


@pytest.mark.parametrize(
    ("provider_error", "expected_message"),
    [
        ({"message": "You have no credits; billing needs attention. token=secret-token alice@example.com", "code": "insufficient_quota"}, "API credits or billing attention"),
        ({"message": "Too many requests; retry shortly.", "code": "rate_limit_exceeded"}, "temporarily rate limited"),
    ],
)
def test_429_provider_errors_are_distinguished_and_safely_logged(
    monkeypatch, caplog, provider_error, expected_message,
):
    class Response:
        is_error = True
        status_code = 429

        def json(self):
            return {"error": provider_error}

    class Client:
        async def post(self, *args, **kwargs):
            return Response()

    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "secret-token")
    real_completion = assistant_service._openai_completion

    async def provider_failure(*args, **kwargs):
        return await real_completion(
            Client(), "secret-token", "https://provider.example/v1", "test-model", [], "required",
        )

    monkeypatch.setattr(assistant_service, "_openai_completion", provider_failure)
    with caplog.at_level(logging.WARNING, logger="backend.assistant_service"):
        response = TestClient(main.app).post(
            "/api/assistant/query", json={"query": "Explain healthcare access."},
        )

    assert response.status_code == 200
    assert expected_message in response.json()["retrieval_notice"]
    assert response.json()["answer_mode"] == "insufficient"
    assert "secret-token" not in response.text
    assert "secret-token" not in caplog.text
    if "secret-token" in provider_error["message"]:
        assert "[redacted]" in caplog.text
        assert "alice@example.com" not in caplog.text


def test_api_validates_zcta_context_before_calling_model(monkeypatch):
    monkeypatch.setattr(main, "research_data", sample_data)
    client = TestClient(main.app)

    response = client.post(
        "/api/assistant/query",
        json={"query": "Compare these areas", "zcta_ids": ["12ab3"]},
    )

    assert response.status_code == 422
    assert "five-digit strings" in response.json()["detail"]


def test_api_returns_structured_answer_after_tool_use(monkeypatch):
    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    responses = iter([
        {
            "tool_calls": [{
                "id": "call-api-1",
                "function": {
                    "name": "get_zcta_indicators",
                    "arguments": '{"zcta5":"43547"}',
                },
            }],
            "content": None,
        },
        {"tool_calls": [], "content": "The published bundle reports a 20% poverty estimate."},
    ])

    async def fake_completion(*args, **kwargs):
        return next(responses)

    monkeypatch.setattr(assistant_service, "_openai_completion", fake_completion)
    client = TestClient(main.app)
    response = client.post(
        "/api/assistant/query",
        json={"query": "What is the poverty estimate?", "zcta_ids": ["43547"]},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert {
        "explanation",
        "supporting_data",
        "documented_evidence",
        "computed_results",
        "ai_interpretation",
        "source_references",
        "zcta_ids",
        "facility_ids",
        "disclaimer",
    }.issubset(body)
    assert body["explanation"] == "The published bundle reports a 20% poverty estimate."
    assert body["computed_results"][0]["data"]["indicators"]["poverty_rate_pct"]["value"] == 20.0
    assert body["zcta_ids"] == ["43547"]
    assert body["source_references"]
    assert body["computed_results"][0]["tool"] == "get_zcta_indicators"
    assert body["disclaimer"]


def test_api_answers_locally_without_model_configuration(monkeypatch):
    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.delenv("AI_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = TestClient(main.app)

    response = client.post(
        "/api/assistant/query",
        json={"query": "What are the research objectives?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["documented_evidence"]
    assert body["source_references"]
    assert body["ai_interpretation"].startswith("Not applicable;")


def test_api_reports_missing_research_bundle(monkeypatch):
    def missing_data():
        raise assistant_service.ResearchDataError("The published study bundle is missing.")

    monkeypatch.setattr(main, "research_data", missing_data)
    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    client = TestClient(main.app)

    response = client.post(
        "/api/assistant/query",
        json={"query": "Explain the available measures."},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "The published study bundle is missing."

