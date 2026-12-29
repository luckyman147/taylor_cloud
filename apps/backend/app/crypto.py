"""Fernet encryption for API keys at rest.

The symmetric secret lives at ``data/.secret_key`` (auto-generated, ``chmod
600``, gitignored). It is loaded once and used to encrypt/decrypt provider keys
so plaintext exists in memory only at call time.

Resilience: a missing secret is generated on demand; a key that fails to
decrypt (e.g. the secret was rotated/lost) is treated as empty rather than
crashing — the user is prompted to re-enter, and stored ciphertext is never
recoverable without the original secret.

Per-user encryption (multi-user auth plan §5.4): ``encrypt_for_user`` /
``decrypt_for_user`` seal ciphertext under a per-user DEK (32 random bytes,
wrapped by the master KEK in ``user_keys.wrapped_dek``, cached in memory).
AES-256-GCM with the ``user_id`` as associated data binds ciphertext to its
owner, so a mis-scoped row cannot be decrypted under another user's key.
"""

import base64
import logging
import os
import secrets
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

logger = logging.getLogger(__name__)

_fernet: Fernet | None = None
_loaded_from: Path | None = None

# user_id -> raw 32-byte DEK. Process-local (single-worker assumption);
# cleared by reset_cache() alongside the KEK.
_dek_cache: dict[str, bytes] = {}

_USER_CIPHER_PREFIX = "v1"


def _secret_path() -> Path:
    return settings.data_dir / ".secret_key"


def _write_secret(path: Path, key: bytes, *, exclusive: bool = False) -> None:
    """Atomically write the secret with 0600 perms.

    The key is written **in full** to a temp file in the same directory (mode
    0600 via ``mkstemp``), fsync'd, then moved into place atomically — so a
    concurrent reader can never observe a partial key. With ``exclusive=True``
    the move is an atomic hard-link that raises ``FileExistsError`` if the
    target already exists (first-run generation must not clobber a secret that
    may already have encrypted data); otherwise it is an atomic replace (used to
    overwrite a corrupt/unreadable secret).
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".secret_key.tmp.")
    tmp = Path(tmp_name)
    try:
        remaining = key
        while remaining:
            written = os.write(fd, remaining)
            if written == 0:
                # Guard against a 0-byte write spinning forever.
                raise OSError("os.write wrote 0 bytes to the secret file")
            remaining = remaining[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        if exclusive:
            # Atomic + exclusive: fails if the target exists, and the linked
            # file is already complete (no partial-read window).
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _load_fernet() -> Fernet:
    """Load (or generate) the Fernet instance, cached per secret path."""
    global _fernet, _loaded_from
    path = _secret_path()
    if _fernet is not None and _loaded_from == path:
        return _fernet

    if path.exists():
        key = path.read_bytes().strip()
        # Re-assert restrictive perms in case the file pre-existed (or was
        # copied) with broader permissions before this hardening (best-effort).
        try:
            os.chmod(path, 0o600)
        except OSError:  # pragma: no cover - platform dependent (e.g. Windows)
            pass
    else:
        key = Fernet.generate_key()
        try:
            _write_secret(path, key, exclusive=True)
            logger.info("Generated new encryption secret at %s", path)
        except FileExistsError:
            # Another caller generated the secret first — use theirs so we
            # never overwrite a key that may already have encrypted data.
            key = path.read_bytes().strip()

    try:
        _fernet = Fernet(key)
    except (ValueError, TypeError):
        # A corrupt/invalid secret would otherwise crash every encrypt/decrypt
        # call. Regenerate a fresh secret (previously stored ciphertext is
        # already unrecoverable) so key save/read flows keep working.
        logger.warning("Invalid encryption secret at %s; regenerating.", path)
        key = Fernet.generate_key()
        _write_secret(path, key)
        _fernet = Fernet(key)
    _loaded_from = path
    return _fernet


def reset_cache() -> None:
    """Drop the cached Fernet (used by tests that point data_dir elsewhere)."""
    global _fernet, _loaded_from
    _fernet = None
    _loaded_from = None
    _dek_cache.clear()


def encrypt(plaintext: str) -> str:
    """Encrypt a plaintext secret; returns ciphertext as a string."""
    if not plaintext:
        return ""
    return _load_fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt(ciphertext: str) -> str:
    """Decrypt ciphertext; returns "" if it can't be decrypted (lost secret)."""
    if not ciphertext:
        return ""
    try:
        return _load_fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError) as e:
        logger.warning("Failed to decrypt a stored API key (secret rotated/lost?): %s", e)
        return ""


# ---------------------------------------------------------------------------
# Per-user data keys (DEK) — multi-user auth plan §5.4
# ---------------------------------------------------------------------------


def generate_dek() -> bytes:
    """A fresh 256-bit data-encryption key."""
    return secrets.token_bytes(32)


def wrap_dek(dek: bytes) -> str:
    """Seal a DEK under the master KEK (``data/.secret_key``)."""
    return _load_fernet().encrypt(dek).decode("utf-8")


def unwrap_dek(wrapped_dek: str) -> bytes:
    """Unseal a DEK with the master KEK. Raises ``InvalidToken`` on failure."""
    return _load_fernet().decrypt(wrapped_dek.encode("utf-8"))


def _get_user_dek(user_id: str) -> bytes:
    """DEK for ``user_id``: memory cache → ``user_keys`` row → create on demand.

    Lazy facade import keeps module import order untouched (the facade has no
    import-time side effects either).
    """
    cached = _dek_cache.get(user_id)
    if cached is not None:
        return cached

    from app.database import db  # noqa: PLC0415 - avoids a crypto<->db import cycle

    row = db.get_user_key_sync(user_id)
    if row is None:
        dek = generate_dek()
        db.put_user_key_sync(user_id, wrapped_dek=wrap_dek(dek), kek_version=1)
    else:
        try:
            dek = unwrap_dek(row["wrapped_dek"])
        except (InvalidToken, ValueError):
            # KEK rotated/lost: ciphertext is unrecoverable; surface as
            # decrypt failure rather than crashing the request.
            logger.error("Failed to unwrap DEK for user %s (KEK rotated?)", user_id)
            raise
        if len(dek) != 32:
            logger.error("Corrupt DEK for user %s", user_id)
            raise ValueError("corrupt DEK")
    _dek_cache[user_id] = dek
    return dek


def encrypt_for_user(user_id: str, plaintext: str) -> str:
    """Encrypt under the caller's DEK. Format: ``v1:<b64 nonce>:<b64 ct>``.

    The ``user_id`` is the AES-GCM associated data, so ciphertext cannot be
    validated under a different user's key even if rows get mis-scoped.
    """
    if not plaintext:
        return ""
    dek = _get_user_dek(user_id)
    nonce = secrets.token_bytes(12)
    ct = AESGCM(dek).encrypt(nonce, plaintext.encode("utf-8"), user_id.encode("utf-8"))
    import base64

    return f"{_USER_CIPHER_PREFIX}:{base64.urlsafe_b64encode(nonce).decode()}:{base64.urlsafe_b64encode(ct).decode()}"


def decrypt_for_user(user_id: str, ciphertext: str) -> str:
    """Decrypt ``encrypt_for_user`` output. Returns "" on any failure
    (matching :func:`decrypt`'s graceful contract)."""
    if not ciphertext:
        return ""
    if not ciphertext.startswith(f"{_USER_CIPHER_PREFIX}:"):
        return ""
    import base64

    try:
        _, nonce_b64, ct_b64 = ciphertext.split(":", 2)
        nonce = base64.urlsafe_b64decode(nonce_b64.encode())
        ct = base64.urlsafe_b64decode(ct_b64.encode())
        dek = _get_user_dek(user_id)
        pt = AESGCM(dek).decrypt(nonce, ct, user_id.encode("utf-8"))
    except Exception as e:  # InvalidTag, KeyError, binascii, missing DEK...
        logger.warning("per-user decrypt failed for user %s: %s", user_id, type(e).__name__)
        return ""
    return pt.decode("utf-8")


def decrypt_any(user_id: str | None, ciphertext: str) -> str:
    """Dual-format read for stored secrets (plan §5.5 step 3).

    ``v1:`` ciphertexts are per-user DEK material and need the owning
    ``user_id`` (AES-GCM AAD); anything else is legacy master-KEK Fernet.
    Returns "" on any failure, matching :func:`decrypt`'s contract — a ``v1:``
    row without a resolvable owner is treated as unreadable rather than
    attempting a DEK for ``None``/unknown identity.
    """
    if not ciphertext:
        return ""
    if ciphertext.startswith(f"{_USER_CIPHER_PREFIX}:"):
        if not user_id:
            logger.warning("per-user ciphertext without a user_id — cannot decrypt")
            return ""
        return decrypt_for_user(user_id, ciphertext)
    return decrypt(ciphertext)
