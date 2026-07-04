"""
FastAPI application exposing:
  GET  /api/v1/anomalies/{region}  — structured REST query
  GET  /api/v1/regions/summary     — aggregate overview
  POST /api/v1/ask                 — natural language -> SQL -> plain English answer
"""
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

from db import get_anomalies_by_region, get_region_summary
from agent import ask_question


app = FastAPI(title="Climate Intelligence API", version="1.0.0")


class AskRequest(BaseModel):
    question: str


class AskResponse(BaseModel):
    question: str
    answer: str


@app.get("/")
def health_check():
    return {"status": "ok", "service": "climate-intelligence-api"}


@app.get("/api/v1/anomalies/{region}")
def anomalies_by_region(region: str, limit: int = Query(default=100, le=1000)):
    """Returns raw anomaly records for a given region, most recent first."""
    try:
        records = get_anomalies_by_region(region, limit=limit)
        if not records:
            raise HTTPException(status_code=404, detail=f"No data found for region '{region}'")
        return {"region": region, "count": len(records), "records": records}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/regions/summary")
def regions_summary():
    """Returns aggregate stats (avg/max anomaly, row counts) per region."""
    try:
        return {"regions": get_region_summary()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/ask", response_model=AskResponse)
def ask(request: AskRequest):
    """Natural language question -> LangChain SQL agent -> plain English answer."""
    if not request.question or not request.question.strip():
        raise HTTPException(status_code=400, detail="question must not be empty")
    try:
        answer = ask_question(request.question)
        return AskResponse(question=request.question, answer=answer)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent failed: {str(e)}")