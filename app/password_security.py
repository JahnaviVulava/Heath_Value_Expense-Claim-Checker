"""Password hashing primitives for future authentication services."""

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError


MIN_PASSWORD_CHARACTERS = 8
MAX_PASSWORD_UTF8_BYTES = 1024

# Explicit Argon2id cost parameters bound resource use in this application.
# Re-benchmark before exposing password verification to network traffic.
_PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=19_456,
    parallelism=1,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def _validate_password(password: str) -> None:
    if not isinstance(password, str):
        raise ValueError("Password must be text.")
    if len(password) < MIN_PASSWORD_CHARACTERS:
        raise ValueError("Password must contain at least 8 characters.")
    try:
        encoded = password.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("Password must be valid UTF-8 text.") from None
    if len(encoded) > MAX_PASSWORD_UTF8_BYTES:
        raise ValueError("Password exceeds the maximum supported length.")


def hash_password(password: str) -> str:
    """Return an Argon2id encoded hash; plaintext is never retained."""
    _validate_password(password)
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, encoded_hash: str) -> bool:
    """Safely verify a password against an Argon2 encoded hash."""
    try:
        _validate_password(password)
        if not isinstance(encoded_hash, str) or not encoded_hash:
            return False
        return bool(_PASSWORD_HASHER.verify(encoded_hash, password))
    except (ValueError, VerifyMismatchError, VerificationError, InvalidHashError, TypeError):
        return False


def password_hash_needs_upgrade(encoded_hash: str) -> bool:
    """Return whether a valid encoded hash uses parameters below this hasher."""
    if not isinstance(encoded_hash, str) or not encoded_hash:
        return False
    try:
        return _PASSWORD_HASHER.check_needs_rehash(encoded_hash)
    except (ValueError, VerificationError, InvalidHashError, TypeError):
        return False


def verify_password_and_update(password: str, encoded_hash: str) -> tuple[bool, str | None]:
    """Verify and return a replacement hash when parameters need upgrading.

    The returned replacement is a hash, never the supplied password. A caller
    can persist it in the same transaction as its authentication operation.
    """
    if not verify_password(password, encoded_hash):
        return False, None
    if password_hash_needs_upgrade(encoded_hash):
        return True, hash_password(password)
    return True, None
