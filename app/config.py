import os
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
DATABASE_PATH = Path(os.getenv("DATABASE_PATH", str(DATA_DIR / "expense_claims.db")))

_default_cors_origins = "http://localhost:5173,http://127.0.0.1:5173"
CORS_ORIGINS = tuple(dict.fromkeys(
    origin.strip().rstrip("/")
    for origin in os.getenv("CORS_ORIGINS", _default_cors_origins).split(",")
    if origin.strip()
))
if "*" in CORS_ORIGINS:
    raise ValueError("CORS_ORIGINS must contain explicit origins; wildcard origins are not allowed.")

DATABASE_BACKEND = os.getenv("DATABASE_BACKEND", "sqlite").strip().lower()
if DATABASE_BACKEND not in {"sqlite", "postgresql"}:
    raise ValueError("DATABASE_BACKEND must be either 'sqlite' or 'postgresql'.")

DATABASE_URL = None
if DATABASE_BACKEND == "postgresql":
    _database_url = os.getenv("DATABASE_URL", "").strip()
    if not _database_url:
        raise ValueError("DATABASE_URL is required when DATABASE_BACKEND is 'postgresql'.")
    try:
        _parsed_database_url = urlsplit(_database_url)
        _parsed_database_url.port  # Validate the port if one was supplied.
        _valid_database_url = (
            _parsed_database_url.scheme.lower() in {"postgres", "postgresql"}
            and _parsed_database_url.hostname is not None
            and bool(_parsed_database_url.path.strip("/"))
        )
    except ValueError:
        _valid_database_url = False
    if not _valid_database_url:
        raise ValueError("DATABASE_URL must be a valid PostgreSQL connection URL.")
    DATABASE_URL = _database_url
