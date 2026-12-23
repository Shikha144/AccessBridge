from __future__ import annotations

import os
import logging
from functools import lru_cache
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from .assistant_service import AssistantProviderError, ResearchData, ResearchDataError, answer_question, configured_provider

_LOGGER = logging.getLogger(__name__)


class AssistantRequest(BaseModel):
    query: str = Field(min_length=3, max_length=2000)
    zcta_ids: list[str] = Field(default_factory=list, max_length=5)


class AssistantSourceReference(BaseModel):
    label: str
    path: str | None = None
    url: str | None = None
    origin: str | None = None
    publisher: str | None = None
    published_date: str | None = None
    retrieved_at: str | None = None
    dataset_vintage: str | None = None


class AssistantEvidence(BaseModel):
    tool: str
    arguments: dict[str, Any]
    data: Any
    source_references: list[AssistantSourceReference]


class AssistantDocumentedEvidence(BaseModel):
    source: str
    excerpt: str
    origin: str | None = None
    publisher: str | None = None
    url: str | None = None
    published_date: str | None = None
    retrieved_at: str | None = None
    dataset_vintage: str | None = None
    limitations: str | None = None


class AssistantAnswerResponse(BaseModel):
    explanation: str
    supporting_data: list[AssistantEvidence]
    documented_evidence: list[AssistantDocumentedEvidence]
    computed_results: list[AssistantEvidence]
    ai_interpretation: str
    source_references: list[AssistantSourceReference]
    zcta_ids: list[str]
    facility_ids: list[str]
    disclaimer: str
    answer_mode: str | None = None
    retrieval_notice: str | None = None


@lru_cache(maxsize=1)
def research_data() -> ResearchData:
    return ResearchData.load()


def _origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


app = FastAPI(title="AccessBridge AI Research Assistant", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins(),
    allow_methods=["GET", "POST"],
    allow_headers=["content-type"],
)


@app.exception_handler(Exception)
async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    _LOGGER.error("Unhandled assistant API error type=%s path=%s", type(exc).__name__, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "The assistant service could not complete the request. Please try again."},
    )


@app.get("/api/assistant/health")
def health() -> dict[str, object]:
    try:
        provider, api_key, model, _ = configured_provider()
        provider_error = None
    except RuntimeError as exc:
        provider, api_key, model = "invalid", None, ""
        provider_error = str(exc)
    try:
        data = research_data()
        row_count = len(data.areas)
        data_available = True
        data_error = None
        facility_source = data.facility_provenance or {}
    except ResearchDataError as exc:
        row_count = 0
        data_available = False
        data_error = str(exc)
        facility_source = {}
    return {
        "status": "ok" if data_available and provider_error is None else "degraded",
        "data_available": data_available,
        "zcta_count": row_count,
        "model_configured": bool(api_key),
        "provider": provider,
        "model": model,
        "provider_error": provider_error,
        "data_error": data_error,
        "facility_source_available": bool(facility_source),
        "facility_source_vintage": facility_source.get("vintage_label"),
        "facility_source_retrieved_date": facility_source.get("retrieved_date"),
        "facility_source_record_count": facility_source.get("source_record_count"),
        "facility_source_manifest": facility_source.get("manifest_name"),
    }


@app.post(
    "/api/assistant/query",
    response_model=AssistantAnswerResponse,
    response_model_exclude_none=True,
)
async def query_assistant(request: AssistantRequest) -> dict[str, object]:
    query = request.query.strip()
    if len(query) < 3:
        raise HTTPException(status_code=422, detail="Enter a research question with at least 3 characters.")
    if any(len(zcta) != 5 or not zcta.isascii() or not zcta.isdigit() for zcta in request.zcta_ids):
        raise HTTPException(status_code=422, detail="Context ZCTA identifiers must be five-digit strings.")
    if len(set(request.zcta_ids)) != len(request.zcta_ids):
        raise HTTPException(status_code=422, detail="Context ZCTA identifiers must be unique.")
    try:
        data = research_data()
        return await answer_question(data, query, request.zcta_ids)
    except ResearchDataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AssistantProviderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except RuntimeError as exc:
        try:
            _, api_key, _, _ = configured_provider()
        except RuntimeError:
            api_key = None
        detail = str(exc)
        if api_key:
            detail = detail.replace(api_key, "[redacted]")
        status = 503 if "API_KEY is not configured" in detail else 502
        raise HTTPException(status_code=status, detail=detail) from exc

