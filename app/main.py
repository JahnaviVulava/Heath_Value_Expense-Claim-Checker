import sqlite3
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.config import CORS_ORIGINS
from app.schemas import ClaimInput
from app.service import evaluate_claim

try:
    import psycopg
    POSTGRES_DATABASE_ERRORS = (psycopg.Error,)
except ImportError:
    # Keep the SQLite-only application importable without the optional driver.
    POSTGRES_DATABASE_ERRORS = ()

app = FastAPI(title="Expense Claim Checker", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(CORS_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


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
    except (sqlite3.Error, OSError):
        # Do not expose local paths, SQL details, or driver diagnostics.
        raise HTTPException(status_code=503, detail="Expense data service unavailable.") from None
    except POSTGRES_DATABASE_ERRORS:
        raise HTTPException(status_code=503, detail="Expense data service unavailable.") from None
