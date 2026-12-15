"""Opaque session and CSRF token primitives."""

from dataclasses import dataclass, field
import hashlib
import hmac
import re
import secrets


TOKEN_BYTES = 32  # 256 bits of entropy per independently generated token.
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


@dataclass(frozen=True)
class GeneratedTokens:
    """Raw values are intentionally hidden from repr and must not be logged."""

    session_token: str = field(repr=False)
    csrf_token: str = field(repr=False)


def generate_tokens() -> GeneratedTokens:
    """Generate independent URL-safe session and CSRF secrets."""
    return GeneratedTokens(
        session_token=secrets.token_urlsafe(TOKEN_BYTES),
        csrf_token=secrets.token_urlsafe(TOKEN_BYTES),
    )


def token_hash(token: str) -> str:
    """SHA-256 hash a token, rejecting malformed input without truncation."""
    if not isinstance(token, str) or not _TOKEN_PATTERN.fullmatch(token):
        raise ValueError("Malformed authentication token.")
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def token_matches_hash(token: str, expected_hash: str) -> bool:
    """Validate a token hash using constant-time comparison."""
    try:
        actual_hash = token_hash(token)
    except ValueError:
        return False
    if not isinstance(expected_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
        return False
    return hmac.compare_digest(actual_hash, expected_hash)
