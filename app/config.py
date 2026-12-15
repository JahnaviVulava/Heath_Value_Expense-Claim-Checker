import os
import re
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

# Operational claim storage is intentionally separate from the read-only
# benchmark database configured above.
APP_ENV = os.getenv("APP_ENV", "production").strip().lower() or "production"
if APP_ENV not in {"local", "development", "test", "staging", "production"}:
    raise ValueError("APP_ENV must be local, development, test, staging, or production.")

APP_DATABASE_BACKEND = os.getenv("APP_DATABASE_BACKEND", "sqlite").strip().lower()
if APP_DATABASE_BACKEND not in {"sqlite", "postgresql"}:
    raise ValueError("APP_DATABASE_BACKEND must be either 'sqlite' or 'postgresql'.")

APP_DATABASE_PATH = Path(os.getenv(
    "APP_DATABASE_PATH", str(ROOT / "instance" / "expense_app.sqlite3")
))
APP_DATABASE_URL = None
if APP_DATABASE_BACKEND == "postgresql":
    _app_database_url = os.getenv("APP_DATABASE_URL", "").strip()
    if not _app_database_url:
        raise ValueError("APP_DATABASE_URL is required when APP_DATABASE_BACKEND is 'postgresql'.")
    try:
        _app_parsed_url = urlsplit(_app_database_url)
        _app_parsed_url.port
        _app_valid_url = (
            _app_parsed_url.scheme.lower() in {"postgres", "postgresql"}
            and _app_parsed_url.hostname is not None
            and bool(_app_parsed_url.path.strip("/"))
        )
    except ValueError:
        _app_valid_url = False
    if not _app_valid_url:
        raise ValueError("APP_DATABASE_URL must be a valid PostgreSQL connection URL.")
    APP_DATABASE_URL = _app_database_url

# Prevent an operator from accidentally pointing operational writes at the
# separately configured benchmark store. Compare target identity without
# retaining or displaying credentials in diagnostics.
if APP_DATABASE_BACKEND == "sqlite":
    _app_sqlite_path = APP_DATABASE_PATH.expanduser().resolve()
    _benchmark_sqlite_path = DATABASE_PATH.expanduser().resolve()
    _same_sqlite_file = _app_sqlite_path == _benchmark_sqlite_path
    try:
        _same_sqlite_file = _same_sqlite_file or (
            _app_sqlite_path.exists() and _benchmark_sqlite_path.exists()
            and _app_sqlite_path.samefile(_benchmark_sqlite_path)
        )
    except OSError:
        raise ValueError("Could not verify that APP_DATABASE_PATH is separate from the benchmark database.") from None
    if _same_sqlite_file:
        raise ValueError("APP_DATABASE_PATH must be separate from the benchmark DATABASE_PATH.")
elif DATABASE_BACKEND == "postgresql" and APP_DATABASE_URL:
    _operational_identity = urlsplit(APP_DATABASE_URL)
    _benchmark_identity = urlsplit(DATABASE_URL or "")
    if (
        _operational_identity.scheme.lower(), _operational_identity.hostname,
        _operational_identity.port, _operational_identity.path,
    ) == (
        _benchmark_identity.scheme.lower(), _benchmark_identity.hostname,
        _benchmark_identity.port, _benchmark_identity.path,
    ):
        raise ValueError("APP_DATABASE_URL must target a database separate from the benchmark DATABASE_URL.")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean value.")


def _positive_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a positive integer.") from None
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value


def _exact_origins(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name)
    values = default if raw is None else tuple(part.strip() for part in raw.split(",") if part.strip())
    normalized = []
    for origin in values:
        try:
            parsed = urlsplit(origin)
            parsed.port  # Validate a supplied port without echoing the origin on failure.
            valid = (
                parsed.scheme.lower() in {"http", "https"}
                and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None
                and parsed.path in {"", "/"}
                and not parsed.query and not parsed.fragment
                and "*" not in origin
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError(f"{name} must contain exact http(s) origins without paths or credentials.")
        normalized.append(f"{parsed.scheme.lower()}://{parsed.netloc.lower()}")
    if not normalized:
        raise ValueError(f"{name} must contain at least one exact origin.")
    return tuple(dict.fromkeys(normalized))


# Authentication, claim access, and administrative routes require enabled
# server-side authentication. The legacy benchmark-backed /claims/check route
# remains disabled outside local, development, and test environments.
AUTH_ENABLED = _env_bool("AUTH_ENABLED", False)
AUTH_RATE_LIMIT_KEY = os.getenv("AUTH_RATE_LIMIT_KEY", "")
if AUTH_ENABLED and len(AUTH_RATE_LIMIT_KEY.encode("utf-8")) < 32:
    raise ValueError("AUTH_RATE_LIMIT_KEY must be configured with at least 32 bytes when authentication is enabled.")
AUTH_SESSION_IDLE_MINUTES = _positive_int("AUTH_SESSION_IDLE_MINUTES", 30)
AUTH_SESSION_ABSOLUTE_HOURS = _positive_int("AUTH_SESSION_ABSOLUTE_HOURS", 12)
if AUTH_SESSION_IDLE_MINUTES >= AUTH_SESSION_ABSOLUTE_HOURS * 60:
    raise ValueError("AUTH_SESSION_IDLE_MINUTES must be shorter than the absolute session lifetime.")

AUTH_COOKIE_NAME = os.getenv(
    "AUTH_COOKIE_NAME", "__Host-expense_session" if APP_ENV == "production" else "expense_session"
).strip()
if not AUTH_COOKIE_NAME or not re.fullmatch(r"[A-Za-z0-9_-]+", AUTH_COOKIE_NAME):
    raise ValueError("AUTH_COOKIE_NAME must be a valid cookie token.")
AUTH_COOKIE_SECURE = _env_bool("AUTH_COOKIE_SECURE", APP_ENV == "production")
if APP_ENV == "production" and not AUTH_COOKIE_SECURE:
    raise ValueError("AUTH_COOKIE_SECURE must be enabled in production.")
if APP_ENV == "production" and not AUTH_COOKIE_NAME.startswith("__Host-"):
    raise ValueError("AUTH_COOKIE_NAME must use the __Host- prefix in production.")

AUTH_COOKIE_SAMESITE = os.getenv("AUTH_COOKIE_SAMESITE", "lax").strip().lower()
if AUTH_COOKIE_SAMESITE not in {"lax", "strict", "none"}:
    raise ValueError("AUTH_COOKIE_SAMESITE must be lax, strict, or none.")
if AUTH_COOKIE_SAMESITE == "none" and not AUTH_COOKIE_SECURE:
    raise ValueError("AUTH_COOKIE_SECURE must be enabled when SameSite is none.")

AUTH_CSRF_HEADER_NAME = os.getenv("AUTH_CSRF_HEADER_NAME", "X-CSRF-Token").strip()
if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", AUTH_CSRF_HEADER_NAME):
    raise ValueError("AUTH_CSRF_HEADER_NAME must be a valid HTTP header name.")
AUTH_ALLOWED_ORIGINS = _exact_origins("AUTH_ALLOWED_ORIGINS", CORS_ORIGINS)
if not set(AUTH_ALLOWED_ORIGINS).issubset(set(CORS_ORIGINS)):
    raise ValueError("AUTH_ALLOWED_ORIGINS must be included in CORS_ORIGINS.")
if AUTH_ENABLED and APP_ENV == "production" and not any(
    origin.startswith("https://") for origin in AUTH_ALLOWED_ORIGINS
):
    raise ValueError("Production authentication requires an explicitly configured HTTPS frontend origin.")

# Local RAG/LLM components are opt-in. Models load only on explicit requests;
# the application and automated tests never download model weights.
AI_EXPLANATIONS_ENABLED = _env_bool("AI_EXPLANATIONS_ENABLED", False)
RAG_EMBEDDING_MODEL = os.getenv("RAG_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2").strip()
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip().rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b").strip()
OLLAMA_TIMEOUT_SECONDS = _positive_int("OLLAMA_TIMEOUT_SECONDS", 45)
_ollama_endpoint = urlsplit(OLLAMA_BASE_URL)
if (_ollama_endpoint.scheme not in {"http", "https"} or not _ollama_endpoint.hostname
        or _ollama_endpoint.username or _ollama_endpoint.password or _ollama_endpoint.query or _ollama_endpoint.fragment):
    raise ValueError("OLLAMA_BASE_URL must be an HTTP(S) origin/path without credentials or query data.")
if not RAG_EMBEDDING_MODEL or not OLLAMA_MODEL:
    raise ValueError("RAG_EMBEDDING_MODEL and OLLAMA_MODEL must be nonblank.")
