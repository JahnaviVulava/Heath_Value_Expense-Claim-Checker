import sqlite3
from fastapi import FastAPI, HTTPException
from app.schemas import ClaimInput
from app.service import evaluate_claim

try:
    import psycopg
    POSTGRES_DATABASE_ERRORS = (psycopg.Error,)
except ImportError:
    # Keep the SQLite-only application importable without the optional driver.
    POSTGRES_DATABASE_ERRORS = ()

app = FastAPI(title="Expense Claim Checker", version="1.0.0")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/version")
def version():
    return {"app_version": "1.0.0", "model_version": "rules-v1"}


@app.post("/claims/check")
def check_claim_endpoint(claim: ClaimInput):
    try:
        return evaluate_claim(claim.model_dump(mode="json"))
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=503, detail=f"Dataset query failed: {exc}") from exc
    except POSTGRES_DATABASE_ERRORS:
        # Driver diagnostics may contain connection details. Keep the API
        # response generic while preserving the existing SQLite response.
        raise HTTPException(status_code=503, detail="PostgreSQL query failed") from None
