"""Bounded retrieval adapters for official public health and publication sources."""

from __future__ import annotations

import asyncio
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

CDC_HOST = "data.cdc.gov"
CDC_DATASET_ID = "qnzd-25i4"  # PLACES: Local Data for Better Health, ZCTA Data, 2025 release
CDC_DATASET_URL = f"https://{CDC_HOST}/d/{CDC_DATASET_ID}"
CDC_API_URL = f"https://{CDC_HOST}/resource/{CDC_DATASET_ID}.json"
NCBI_HOST = "eutils.ncbi.nlm.nih.gov"
NCBI_ESEARCH_URL = f"https://{NCBI_HOST}/entrez/eutils/esearch.fcgi"
NCBI_EFETCH_URL = f"https://{NCBI_HOST}/entrez/eutils/efetch.fcgi"
NCBI_PUBMED_URL = "https://pubmed.ncbi.nlm.nih.gov/"
_CACHE_MAX_ITEMS = 128
_CACHE: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]]]] = {}
_NCBI_LOCK = asyncio.Lock()
_NCBI_NEXT_ALLOWED = 0.0
_STOPWORDS = {
    "about", "access", "and", "are", "area", "areas", "based", "current", "data", "does", "for", "from",
    "health", "healthcare", "how", "in", "latest", "local", "measure", "measures", "of", "on", "the", "their",
    "this", "through", "what", "which", "with", "zcta", "zctas",
}


@dataclass(frozen=True)
class RetrievalSettings:
    enabled: bool = True
    timeout_seconds: float = 8.0
    cache_seconds: int = 900
    max_results: int = 5
    ncbi_email: str = ""
    ncbi_api_key: str = ""

    @classmethod
    def from_env(cls) -> "RetrievalSettings":
        def bounded_int(name: str, default: int, low: int, high: int) -> int:
            try:
                value = int(os.getenv(name, str(default)))
            except ValueError:
                return default
            return min(high, max(low, value))

        try:
            timeout = float(os.getenv("ONLINE_RETRIEVAL_TIMEOUT_SECONDS", "8"))
        except ValueError:
            timeout = 8.0
        return cls(
            enabled=os.getenv("ONLINE_RETRIEVAL_ENABLED", "true").strip().lower() not in {"0", "false", "no", "off"},
            timeout_seconds=min(20.0, max(1.0, timeout)),
            cache_seconds=bounded_int("ONLINE_RETRIEVAL_CACHE_SECONDS", 900, 0, 86_400),
            max_results=bounded_int("ONLINE_RETRIEVAL_MAX_RESULTS", 5, 1, 10),
            ncbi_email=os.getenv("NCBI_EMAIL", "").strip(),
            ncbi_api_key=os.getenv("NCBI_API_KEY", "").strip(),
        )


@dataclass
class RetrievalOutcome:
    evidence: list[dict[str, Any]] = field(default_factory=list)
    attempted_sources: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


class OnlineRetrievalError(RuntimeError):
    """Safe retrieval failure without request URLs or user query text."""


def _validate_source_url(url: str, allowed_host: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != allowed_host or parsed.username or parsed.password:
        raise OnlineRetrievalError("Online retrieval rejected a URL outside its approved source host.")


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _cached(key: tuple[Any, ...], ttl: int) -> list[dict[str, Any]] | None:
    entry = _CACHE.get(key)
    if entry is None:
        return None
    expires, results = entry
    if expires <= time.monotonic():
        _CACHE.pop(key, None)
        return None
    return [dict(item) for item in results]


def _cache(key: tuple[Any, ...], ttl: int, results: list[dict[str, Any]]) -> None:
    if ttl <= 0:
        return
    if len(_CACHE) >= _CACHE_MAX_ITEMS:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = (time.monotonic() + ttl, [dict(item) for item in results])


def clear_cache() -> None:
    _CACHE.clear()


def _terms(query: str) -> set[str]:
    return {term for term in re.findall(r"[a-z0-9]{3,}", query.casefold()) if term not in _STOPWORDS}


def is_health_query(query: str) -> bool:
    normalized = query.casefold()
    return bool(re.search(
        r"\b(?:health|healthcare|medical|clinical|public health|health center|clinic|insurance|poverty|food insecurity|"
        r"diabetes|depression|blood pressure|disability|access barrier|accessibility|hrsa|places)\b", normalized,
    ))


def _source_plan(query: str, zctas: list[str]) -> list[str]:
    normalized = query.casefold()
    current_or_literature = bool(re.search(
        r"\b(?:current|currently|latest|newest|recent|today|updated|literature|studies|study|research|publications?|"
        r"guidelines?)\b", normalized,
    ))
    sources: list[str] = []
    if zctas and is_health_query(query):
        sources.append("cdc_places")
    if is_health_query(query) and (current_or_literature or not zctas):
        sources.append("pubmed")
    return sources


def _cdc_relevance(row: dict[str, Any], query_terms: set[str]) -> int:
    searchable = " ".join(str(row.get(key) or "") for key in (
        "measure", "short_question_text", "category", "data_value_type", "datasource",
    )).casefold()
    return sum(1 for term in query_terms if term in searchable)


def _cdc_evidence(row: dict[str, Any], retrieved_at: str, request_url: str) -> dict[str, Any]:
    zcta = str(row.get("locationname") or "")
    measure = str(row.get("measure") or row.get("short_question_text") or "CDC PLACES measure")
    value = row.get("data_value")
    unit = str(row.get("data_value_unit") or "")
    year = str(row.get("year") or "unspecified year")
    interval = ""
    if row.get("low_confidence_limit") not in (None, "") and row.get("high_confidence_limit") not in (None, ""):
        interval = f"; reported confidence limits {row['low_confidence_limit']} to {row['high_confidence_limit']} {unit}".rstrip()
    excerpt = (
        f"CDC PLACES 2025 release, ZCTA {zcta}: {measure} = {value} {unit} (estimate year {year}){interval}. "
        "This is a CDC model-based area estimate; compare it with AccessBridge values only after checking measure definitions, denominators, and vintages."
    )
    return {
        "origin": "external",
        "source": "CDC PLACES: Local Data for Better Health, ZCTA Data, 2025 release",
        "excerpt": excerpt,
        "publisher": "Centers for Disease Control and Prevention",
        "source_url": request_url,
        "published_date": None,
        "retrieved_at": retrieved_at,
        "dataset_vintage": f"CDC PLACES 2025 release; estimate year {year}",
        "limitations": "CDC model-based ZCTA estimate; it is not an AccessBridge calculation and may use different definitions or denominators.",
    }


async def _retrieve_cdc(
    client: httpx.AsyncClient, query: str, zctas: list[str], settings: RetrievalSettings,
) -> list[dict[str, Any]]:
    if not zctas:
        return []
    safe_zctas = sorted({zcta for zcta in zctas if re.fullmatch(r"\d{5}", zcta)})[:5]
    if not safe_zctas:
        return []
    cache_key = ("cdc_places", tuple(safe_zctas), query.casefold(), settings.max_results)
    cached = _cached(cache_key, settings.cache_seconds)
    if cached is not None:
        return cached
    _validate_source_url(CDC_API_URL, CDC_HOST)
    where = "locationname in (" + ",".join(f"'{zcta}'" for zcta in safe_zctas) + ")"
    response = await client.get(CDC_API_URL, params={"$where": where, "$limit": "250", "$order": "locationname,measure"})
    response.raise_for_status()
    try:
        rows = response.json()
    except (ValueError, TypeError) as exc:
        raise OnlineRetrievalError("CDC PLACES returned malformed JSON.") from exc
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise OnlineRetrievalError("CDC PLACES returned an unexpected data shape.")
    retrieved_at = _stamp()
    request_url = str(response.request.url)
    terms = _terms(query)
    ranked = sorted(
        (( _cdc_relevance(row, terms), row) for row in rows),
        key=lambda item: (-item[0], str(item[1].get("locationname", "")), str(item[1].get("measure", ""))),
    )
    selected = [row for relevance, row in ranked if relevance > 0][:settings.max_results]
    evidence = [_cdc_evidence(row, retrieved_at, request_url) for row in selected]
    _cache(cache_key, settings.cache_seconds, evidence)
    return evidence


def _ncbi_parameters(settings: RetrievalSettings) -> dict[str, str]:
    params = {"tool": "accessbridge_research_assistant"}
    if settings.ncbi_email:
        params["email"] = settings.ncbi_email
    if settings.ncbi_api_key:
        params["api_key"] = settings.ncbi_api_key
    return params


async def _pace_ncbi() -> None:
    global _NCBI_NEXT_ALLOWED
    async with _NCBI_LOCK:
        wait = _NCBI_NEXT_ALLOWED - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
        _NCBI_NEXT_ALLOWED = time.monotonic() + 0.36


def _pub_date(article: ET.Element) -> str | None:
    date = article.find(".//PubDate")
    if date is None:
        return None
    pieces = [element.text.strip() for element in list(date) if element.text and element.text.strip()]
    return " ".join(pieces) or None


async def _retrieve_pubmed(
    client: httpx.AsyncClient, query: str, settings: RetrievalSettings,
) -> list[dict[str, Any]]:
    normalized = " ".join(query.split())[:300]
    cache_key = ("pubmed", normalized.casefold(), settings.max_results)
    cached = _cached(cache_key, settings.cache_seconds)
    if cached is not None:
        return cached
    _validate_source_url(NCBI_ESEARCH_URL, NCBI_HOST)
    base = _ncbi_parameters(settings)
    await _pace_ncbi()
    search_response = await client.get(NCBI_ESEARCH_URL, params={
        **base, "db": "pubmed", "term": normalized, "retmax": str(settings.max_results), "retmode": "json", "sort": "date",
    })
    search_response.raise_for_status()
    try:
        result = search_response.json()["esearchresult"]
        ids = result.get("idlist", [])
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise OnlineRetrievalError("PubMed returned malformed search results.") from exc
    if not isinstance(ids, list) or any(not re.fullmatch(r"\d+", str(item)) for item in ids):
        raise OnlineRetrievalError("PubMed returned an unexpected search result shape.")
    ids = [str(item) for item in ids[:settings.max_results]]
    if not ids:
        _cache(cache_key, settings.cache_seconds, [])
        return []
    _validate_source_url(NCBI_EFETCH_URL, NCBI_HOST)
    await _pace_ncbi()
    fetch_response = await client.get(NCBI_EFETCH_URL, params={
        **base, "db": "pubmed", "id": ",".join(ids), "retmode": "xml",
    })
    fetch_response.raise_for_status()
    try:
        root = ET.fromstring(fetch_response.text)
    except (ET.ParseError, ValueError) as exc:
        raise OnlineRetrievalError("PubMed returned malformed article records.") from exc
    retrieved_at = _stamp()
    evidence: list[dict[str, Any]] = []
    for article in root.findall(".//PubmedArticle")[:settings.max_results]:
        pmid = article.findtext(".//PMID")
        title = " ".join("".join(article.find(".//ArticleTitle").itertext()).split()) if article.find(".//ArticleTitle") is not None else "PubMed record"
        abstract_parts = [" ".join("".join(node.itertext()).split()) for node in article.findall(".//Abstract/AbstractText")]
        abstract = " ".join(part for part in abstract_parts if part)[:1200]
        if not pmid or not re.fullmatch(r"\d+", pmid) or not abstract:
            continue
        evidence.append({
            "origin": "external",
            "source": f"PubMed: {title}",
            "excerpt": f"{title}. {abstract}",
            "publisher": "U.S. National Library of Medicine, PubMed",
            "source_url": f"{NCBI_PUBMED_URL}{pmid}/",
            "published_date": _pub_date(article),
            "retrieved_at": retrieved_at,
            "dataset_vintage": None,
            "limitations": "A PubMed search result is not a systematic review; evaluate the publication design, population, date, and applicability before drawing conclusions.",
        })
    _cache(cache_key, settings.cache_seconds, evidence)
    return evidence


async def retrieve_online_evidence(
    query: str,
    zctas: list[str] | None = None,
    settings: RetrievalSettings | None = None,
    client: httpx.AsyncClient | None = None,
) -> RetrievalOutcome:
    """Fetch only relevant records from allowlisted official APIs; never accepts a URL from users."""
    settings = settings or RetrievalSettings.from_env()
    outcome = RetrievalOutcome()
    if not settings.enabled:
        outcome.failures.append("Online retrieval is disabled by server configuration.")
        return outcome
    plan = _source_plan(query, zctas or [])
    if not plan:
        return outcome
    owned_client = client is None
    client = client or httpx.AsyncClient(
        timeout=httpx.Timeout(settings.timeout_seconds, connect=min(settings.timeout_seconds, 3.0)),
        headers={"User-Agent": "AccessBridge-Research-Assistant/1.0"},
    )
    try:
        for source in plan:
            outcome.attempted_sources.append(source)
            try:
                if source == "cdc_places":
                    evidence = await _retrieve_cdc(client, query, zctas or [], settings)
                else:
                    evidence = await _retrieve_pubmed(client, query, settings)
                outcome.evidence.extend(evidence)
            except httpx.TimeoutException:
                outcome.failures.append(f"{source} retrieval timed out.")
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                outcome.failures.append(f"{source} returned HTTP {status}.")
            except httpx.HTTPError:
                outcome.failures.append(f"{source} could not be reached.")
            except OnlineRetrievalError as exc:
                outcome.failures.append(str(exc))
    finally:
        if owned_client:
            await client.aclose()
    return outcome
