import asyncio

from fastapi.testclient import TestClient

from backend import assistant_service, main
from backend.assistant_service import ResearchData, execute_tool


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


def test_answer_requires_tool_output_and_returns_structured_evidence(monkeypatch):
    data = sample_data()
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
    assert result["supporting_data"][0]["data"]["indicators"]["poverty_rate_pct"]["value"] == 20.0
    assert result["zcta_ids"] == ["43547"]
    assert "BPS-1" in result["facility_ids"]
    assert result["source_references"]
    assert "not individual healthcare access" in result["disclaimer"]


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
    body = response.json()
    assert body["explanation"] == "The published bundle reports a 20% poverty estimate."
    assert body["supporting_data"][0]["data"]["indicators"]["poverty_rate_pct"]["value"] == 20.0
    assert body["zcta_ids"] == ["43547"]
    assert body["source_references"]
    assert body["disclaimer"]


def test_api_reports_missing_model_configuration(monkeypatch):
    monkeypatch.setattr(main, "research_data", sample_data)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = TestClient(main.app)

    response = client.post(
        "/api/assistant/query",
        json={"query": "Explain the available measures."},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "OPENAI_API_KEY is not configured on the backend."


def test_api_reports_missing_research_bundle(monkeypatch):
    def missing_data():
        raise assistant_service.ResearchDataError("The published study bundle is missing.")

    monkeypatch.setattr(main, "research_data", missing_data)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    client = TestClient(main.app)

    response = client.post(
        "/api/assistant/query",
        json={"query": "Explain the available measures."},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "The published study bundle is missing."
