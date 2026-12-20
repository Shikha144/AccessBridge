from __future__ import annotations

import os
from functools import lru_cache

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .assistant_service import ResearchData, ResearchDataError, answer_question, configured_api


class AssistantRequest(BaseModel):
    query: str = Field(min_length=3, max_length=2000)
    zcta_ids: list[str] = Field(default_factory=list, max_length=5)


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


@app.get("/api/assistant/health")
def health() -> dict[str, object]:
    api_key, model, _ = configured_api()
    try:
        row_count = len(research_data().areas)
        data_available = True
        data_error = None
    except ResearchDataError as exc:
        row_count = 0
        data_available = False
        data_error = str(exc)
    return {
        "status": "ok" if data_available else "degraded",
        "data_available": data_available,
        "zcta_count": row_count,
        "model_configured": bool(api_key),
        "model": model,
        "data_error": data_error,
    }


@app.post("/api/assistant/query")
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
    except RuntimeError as exc:
        status = 503 if "OPENAI_API_KEY is not configured" in str(exc) else 502
        raise HTTPException(status_code=status, detail=str(exc)) from exc
