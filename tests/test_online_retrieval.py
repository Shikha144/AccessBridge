from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from backend import online_retrieval as online


def cdc_row(**changes):
    row = {
        "year": "2023",
        "locationname": "43547",
        "datasource": "BRFSS",
        "category": "Health Outcomes",
        "measure": "Diabetes among adults",
        "data_value_unit": "%",
        "data_value_type": "Crude prevalence",
        "data_value": "12.4",
        "low_confidence_limit": "10.1",
        "high_confidence_limit": "14.9",
        "short_question_text": "Diabetes",
    }
    row.update(changes)
    return row


def settings(**changes):
    values = {
        "enabled": True,
        "timeout_seconds": 1,
        "cache_seconds": 60,
        "max_results": 5,
        "ncbi_email": "",
        "ncbi_api_key": "",
    }
    values.update(changes)
    return online.RetrievalSettings(**values)


def test_cdc_places_retrieval_is_scoped_to_zcta_and_returns_provenance():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=[cdc_row()])

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await online.retrieve_online_evidence(
                "What are current diabetes estimates for ZCTA 43547?", ["43547"], settings(), client,
            )

    online.clear_cache()
    result = asyncio.run(run())
    assert result.attempted_sources == ["cdc_places", "pubmed"]
    evidence = next(item for item in result.evidence if item["publisher"] == "Centers for Disease Control and Prevention")
    assert "ZCTA 43547" in evidence["excerpt"]
    assert "12.4 %" in evidence["excerpt"]
    assert evidence["origin"] == "external"
    assert evidence["dataset_vintage"] == "CDC PLACES 2025 release; estimate year 2023"
    assert evidence["retrieved_at"].endswith("Z")
    assert evidence["source_url"].startswith("https://data.cdc.gov/resource/qnzd-25i4.json?")
    assert "43547" in str(seen[0].url)


def test_pubmed_retrieval_parses_publication_metadata_and_canonical_links():
    xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID><Article>
    <ArticleTitle>Community health access study</ArticleTitle><Abstract><AbstractText>Study abstract text.</AbstractText></Abstract>
    <Journal><JournalIssue><PubDate><Year>2024</Year><Month>Feb</Month></PubDate></JournalIssue></Journal>
    </Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""

    def handler(request):
        if request.url.path.endswith("esearch.fcgi"):
            return httpx.Response(200, json={"esearchresult": {"idlist": ["12345"]}})
        return httpx.Response(200, text=xml)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await online.retrieve_online_evidence(
                "What does recent research say about healthcare access?", [], settings(), client,
            )

    online.clear_cache()
    result = asyncio.run(run())
    assert result.attempted_sources == ["pubmed"]
    assert len(result.evidence) == 1
    item = result.evidence[0]
    assert item["publisher"] == "U.S. National Library of Medicine, PubMed"
    assert item["published_date"] == "2024 Feb"
    assert item["source_url"] == "https://pubmed.ncbi.nlm.nih.gov/12345/"
    assert item["retrieved_at"].endswith("Z")
    assert "Study abstract text." in item["excerpt"]


@pytest.mark.parametrize("payload", [None, {"unexpected": "shape"}])
def test_cdc_empty_or_malformed_shape_returns_no_fabricated_evidence(payload):
    def handler(request):
        if "eutils" in request.url.path:
            return httpx.Response(200, json={"esearchresult": {"idlist": []}})
        return httpx.Response(200, json=[] if payload is None else payload)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await online.retrieve_online_evidence(
                "What is the current diabetes estimate for ZCTA 43547?", ["43547"], settings(), client,
            )

    online.clear_cache()
    result = asyncio.run(run())
    assert not result.evidence
    if payload is None:
        assert not result.failures
    else:
        assert "unexpected data shape" in result.failures[0]


def test_cdc_malformed_json_and_http_rate_limit_are_reported_safely():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(200, text="not-json")
        return httpx.Response(429, json={"error": "private detail"})

    async def run(query):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await online.retrieve_online_evidence(query, ["43547"], settings(), client)

    online.clear_cache()
    malformed = asyncio.run(run("current diabetes estimate for ZCTA 43547"))
    limited = asyncio.run(run("current poverty estimate for ZCTA 43547"))
    assert malformed.evidence == []
    assert "malformed JSON" in malformed.failures[0]
    assert limited.evidence == []
    assert "HTTP 429" in limited.failures[0]
    assert "private detail" not in limited.failures[0]


def test_retrieval_timeout_is_a_source_specific_failure():
    def handler(request):
        raise httpx.ReadTimeout("private URL and query details")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await online.retrieve_online_evidence(
                "current diabetes estimate for ZCTA 43547", ["43547"], settings(), client,
            )

    result = asyncio.run(run())
    assert result.evidence == []
    assert result.failures == ["cdc_places retrieval timed out.", "pubmed retrieval timed out."]


def test_invalid_or_unapproved_source_urls_are_rejected():
    with pytest.raises(online.OnlineRetrievalError, match="approved source host"):
        online._validate_source_url("https://evil.example/resource?q=private", online.CDC_HOST)
    with pytest.raises(online.OnlineRetrievalError, match="approved source host"):
        online._validate_source_url("http://data.cdc.gov/resource/qnzd-25i4.json", online.CDC_HOST)


def test_cdc_cache_avoids_duplicate_requests():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=[cdc_row()])

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            first = await online.retrieve_online_evidence("diabetes estimate for ZCTA 43547", ["43547"], settings(), client)
            second = await online.retrieve_online_evidence("diabetes estimate for ZCTA 43547", ["43547"], settings(), client)
            return first, second

    online.clear_cache()
    first, second = asyncio.run(run())
    assert len(calls) == 1
    assert first.evidence == second.evidence


def test_disabled_online_retrieval_does_not_make_a_request():
    async def run():
        return await online.retrieve_online_evidence(
            "current diabetes estimate for ZCTA 43547", ["43547"], settings(enabled=False),
        )

    result = asyncio.run(run())
    assert result.evidence == []
    assert result.attempted_sources == []
    assert "disabled" in result.failures[0]
