"""TOTP (RFC 6238) + recovery codes (auth plan §3.3).

Google Authenticator-compatible: 30 s step, 6 digits, SHA-1, 160-bit
base32 secret (``pyotp.random_base32(32)``). The otpauth URI is returned
**once** at enrollment and rendered as a QR client-side — the secret never
travels again.

Recovery codes: ``XXXX-XXXX-XXXX`` from a 30-char alphabet without
``0O1IL`` (``ABCDEFGHJKMNPQRSTVWXYZ23456789``), 60 bits each. Stored as
SHA-256(normalized); one code = one login, burned atomically via the
single-use claim primitive.
"""

import secrets

import pyotp

# No 0/O/1/I/L — avoids transcription errors on a sheet of paper.
_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
_CODE_CHARS = 12  # 12 × log2(30) ≈ 59 bits ("60-bit each" per plan)
ISSUER = "Taylor"


def generate_secret() -> str:
    """160-bit base32 TOTP secret (Google Authenticator compatible)."""
    return pyotp.random_base32(length=32)


def otpauth_uri(secret: str, account_name: str, issuer: str = ISSUER) -> str:
    """otpauth:// URI for QR provisioning."""
    totp = pyotp.TOTP(secret)
    return totp.provisioning_uri(name=account_name, issuer_name=issuer)


def verify_totp(secret: str, code: str) -> bool:
    """Verify a 6-digit code with ±1 window (30 s drift)."""
    if not secret or not code:
        return False
    normalized = "".join(code.split())
    if len(normalized) != 6 or not normalized.isdigit():
        return False
    try:
        return bool(pyotp.TOTP(secret).verify(normalized, valid_window=1))
    except Exception:  # malformed secret — treat as failure, never crash login
        return False


def generate_recovery_codes(count: int = 10) -> list[str]:
    """Display-once codes (10 per plan §3.3): ``XXXX-XXXX-XXXX``."""
    codes = []
    for _ in range(count):
        body = "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_CHARS))
        codes.append("-".join(body[i : i + 4] for i in range(0, 12, 4)))
    return codes


def normalize_recovery_code(code: str) -> str:
    """Uppercase + strip separators so ``abcd-efgh-jkmn`` == ``ABCDEFGHEFGHJKMN``."""
    return "".join(code.split()).upper().replace("-", "")
