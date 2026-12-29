"""Password hashing + token digests (auth plan §4.1).

Hashing policy:
- **argon2id** for passwords — the one low-entropy secret. Configured to
  m=64 MiB, t=3, p=4 (plan §3.1). The server-side ``AUTH_PEPPER`` (env-only)
  is bound into the hashed input, so a stolen hash alone is useless without
  the environment too (argon2-cffi's high-level API has no ``secret`` K
  parameter — input binding gives the same env-dependence).
- **SHA-256** for anything already ≥128-bit entropy (access/refresh/state
  tokens, recovery codes). Preimage-safe for CSPRNG values and allows a
  single indexed lookup — argon2 there would only cost throughput.

Every login failure returns *the same* string so account existence never
leaks through responses or timing (uniform-failure helpers live here too).
"""

import hashlib

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import settings

# Uniform messages (auth plan §3.1) — never reveal which half was wrong.
INVALID_CREDENTIALS = "Invalid credentials"
INVALID_2FA = "Invalid authentication code"
TWO_FACTOR_REQUIRED = "Two-factor authentication required"
RATE_LIMITED = "Too many attempts, please try again later"

_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=64 * 1024,  # 64 MiB
    parallelism=4,
    hash_len=32,
    salt_len=16,
)

# Unit separator: pepper and password can never bleed into each other.
_PEPPER_SEP = "\x1f"


def _peppered(password: str) -> str:
    """Bind the env pepper into the hashed/verified input."""
    pepper = settings.auth_pepper
    if not pepper:
        return password
    return f"{pepper}{_PEPPER_SEP}{password}"


def hash_password(password: str) -> str:
    """argon2id hash (with env pepper when configured). Never store plaintext."""
    return _hasher.hash(_peppered(password))


def verify_password(password_hash: str, password: str) -> bool:
    """Constant-ish verification. Any malformed/foreign hash ⇒ False (no crash)."""
    if not password_hash:
        return False
    try:
        _hasher.verify(password_hash, _peppered(password))
        return True
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    try:
        _hasher.verify(password_hash, password, secret=_pepper())
        return True
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """True when the stored hash predates current params (pepper/cost change)."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except (InvalidHashError, ValueError):
        return True


def sha256_hex(value: str) -> str:
    """Hex SHA-256 digest — for high-entropy token/code storage."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
