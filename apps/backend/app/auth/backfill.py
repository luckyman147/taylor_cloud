"""First-boot owner provisioning (auth plan §5.5).

Runs from the ``main.py`` lifespan after the schema migrations:

1. ``ensure_owner_user`` — creates the ``owner`` account when the ``users``
   table is empty; password from ``OWNER_INITIAL_PASSWORD``, otherwise
   generated and printed **once**.
2. ``stamp_user_rows`` — claims every legacy ``NULL``/``'local'`` ``user_id``
   row for its owning user and moves the pre-multi-user flat upload dirs into
   the per-user layout. Idempotent; runs on every auth-enabled boot.
3. ``reencrypt_api_keys_to_deks`` — re-seals KEK-encrypted ``api_keys``
   ciphertexts (LLM keys, smtp slot) under each owning user's per-user DEK.
   Idempotent; runs on every auth-enabled boot.
4. ``migrate_github_token_file`` — folds the legacy plaintext
   ``data/github_token.json`` into the owner's ``users.github_token_enc``
   column and retires the file (plan §7). One-time; auth-enabled boots only.
5. ``auto_verify_legacy_users`` — one-time: every account that predates
   email verification is marked verified so the Phase 6 gate only ever
   applies to accounts registered after it shipped (plan §6).

The per-user DEK is created lazily on first ``encrypt_for_user``.
"""

import json
import logging
import secrets
import shutil
from datetime import datetime, timezone
from pathlib import Path

from app.auth.hashing import hash_password
from app.config import settings
from app.database import db

logger = logging.getLogger(__name__)

OWNER_USERNAME = "owner"
OWNER_EMAIL = "owner@localhost"


async def ensure_owner_user() -> dict | None:
    """Create the owner account + seed ``user_settings`` (idempotent).

    Returns the owner dict when created, None when users already exist.
    """
    if await db.count_users() > 0:
        return None

    password = settings.owner_initial_password or secrets.token_urlsafe(18)
    generated = not settings.owner_initial_password
    owner = await db.create_user(
        email=OWNER_EMAIL,
        username=OWNER_USERNAME,
        password_hash=hash_password(password),
        role="owner",
    )

    if generated:
        # Printed exactly once, at creation (plan §5.5). Choose your own with
        # OWNER_INITIAL_PASSWORD to avoid this line ever appearing.
        logger.warning(
            "Owner account created — username '%s' password: %s "
            "(set OWNER_INITIAL_PASSWORD in .env to pick your own; "
            "this is the only time it is shown)",
            OWNER_USERNAME,
            password,
        )
    else:
        logger.info("Owner account created (password from OWNER_INITIAL_PASSWORD)")

    await _seed_owner_settings(owner["user_id"])
    return owner


async def _seed_owner_settings(user_id: str) -> None:
    """§5.5 step 4: carry data/config.json's user-facing fields into the
    owner's ``user_settings`` row (readers keep using config.json until
    Phase 3 switches them over)."""
    config_path = settings.config_path
    if not config_path.exists():
        return
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("config.json unreadable — skipping user_settings seed")
        return
    if isinstance(data, dict) and data:
        await db.put_user_settings(user_id, data)
        logger.info("Seeded owner user_settings from config.json (%d keys)", len(data))


async def stamp_user_rows() -> None:
    """§5.5 step 2: claim legacy ``NULL``/``'local'`` rows + uploads (idempotent).

    Runs on every auth-enabled boot, right after :func:`ensure_owner_user`.
    Under ``AUTH_ENABLED=false`` it does nothing — legacy rows keep their
    ``NULL``/``local`` values while scoping is off (plan §10).

    Target resolution:

    - **exactly one user** → everything belongs to them (the normal upgrade
      path: empty ``users`` table → owner is created → legacy data is theirs);
    - **several users** → ``'local'`` rows are the pre-auth single-user data
      and go to the owner-role account; ``NULL`` rows are ambiguous (created
      outside any request) and are left untouched with a warning.
    """
    if not settings.auth_enabled:
        return

    users = await db.list_users()
    if not users:
        # ensure_owner_user runs first — an empty table means nothing to stamp.
        return

    if len(users) == 1:
        target, include_null = users[0]["user_id"], True
    else:
        owners = [u for u in users if u["role"] == "owner"]
        if len(owners) != 1:
            logger.warning(
                "Row stamping skipped: %d owner-role users, cannot resolve the "
                "legacy data's owner",
                len(owners),
            )
            return
        target, include_null = owners[0]["user_id"], False

    stamped, null_left = await db.stamp_legacy_rows(target, include_null=include_null)
    if stamped:
        logger.info("Stamped %d legacy rows to user %s", stamped, target)
    if null_left:
        logger.warning(
            "%d rows still have NULL user_id (ambiguous with %d users) — they "
            "stay invisible to every account until stamped manually",
            null_left,
            len(users),
        )

    _move_legacy_uploads(target)


async def reencrypt_api_keys_to_deks() -> None:
    """§5.5 step 3: re-seal legacy master-KEK ``api_keys`` under owner DEKs.

    Idempotent (``v1:`` rows are skipped), runs on every auth-enabled boot
    right after :func:`stamp_user_rows`, and never fails the boot: each row
    converts independently — an undecryptable ciphertext (lost KEK) or an
    unresolvable owner (``'local'``/NULL after an ambiguous multi-user
    stamping) just keeps its existing format, which the dual-format read path
    (``crypto.decrypt_any``) handles anyway.

    Rows whose ``user_id`` does not resolve to an existing account are left
    untouched on purpose: sealing under a nonexistent owner would create an
    orphan ``user_keys`` row, and a stamping pass may later move the row to a
    real owner (the stamp only touches ``'local'``/NULL, never a converted
    ``v1:`` row's owner, so already-converted rows stay stable).
    """
    if not settings.auth_enabled:
        return

    from app.crypto import decrypt, encrypt_for_user

    users = {user["user_id"] for user in await db.list_users()}
    if not users:
        return

    reencrypted = skipped = failed = 0
    for row in db.get_api_key_rows():
        user_id, ciphertext = row["user_id"], row["ciphertext"]
        if not user_id or user_id not in users or ciphertext.startswith("v1:"):
            skipped += 1
            continue
        plaintext = decrypt(ciphertext)
        if not plaintext:
            logger.warning(
                "api_keys[%s]: legacy ciphertext unreadable (KEK rotated/lost?) — "
                "left as-is",
                row["provider"],
            )
            failed += 1
            continue
        try:
            sealed = encrypt_for_user(user_id, plaintext)
            await db.reencrypt_api_key_row(row["provider"], user_id, sealed)
            reencrypted += 1
        except Exception as exc:  # per-row isolation: one bad row never blocks boot
            logger.warning(
                "api_keys[%s]: re-encryption failed (%s) — left as-is",
                row["provider"],
                exc,
            )
            failed += 1
    if reencrypted:
        logger.info(
            "Re-encrypted %d api_keys rows to per-user DEKs (skipped %d, failed %d)",
            reencrypted,
            skipped,
            failed,
        )


async def migrate_github_token_file() -> None:
    """Plan §7: fold the legacy plaintext ``data/github_token.json`` into the
    owner's ``users.github_token_enc`` column (one-time, idempotent).

    A missing file is a no-op (fresh installs never had one). Under
    ``AUTH_ENABLED=false`` nothing happens — the file keeps serving the
    legacy single-user flow untouched. On success the file is renamed to
    ``github_token.json.migrated`` so a later auth-disabled boot can still
    recover the plaintext while the sealed column is authoritative.

    The legacy ``oauth_state`` key is dropped rather than migrated: states
    now live single-use in the ``auth_state`` table.
    """
    if not settings.auth_enabled:
        return

    from app.routers.github import _TOKEN_FILE

    if not _TOKEN_FILE.exists():
        return

    try:
        data = json.loads(_TOKEN_FILE.read_text())
    except (OSError, ValueError):
        logger.warning("github_token.json unreadable — left in place")
        return
    if not isinstance(data, dict) or not data:
        logger.warning("github_token.json malformed — left in place")
        return
    data.pop("oauth_state", None)

    owners = [u for u in await db.list_users() if u["role"] == "owner"]
    if len(owners) != 1:
        logger.warning(
            "github_token.json not migrated: %d owner-role users — connect "
            "GitHub again from settings instead",
            len(owners),
        )
        return
    owner_id = owners[0]["user_id"]

    if await db.get_user_github(owner_id) is not None:
        logger.info("Owner already has a GitHub connection — retiring legacy file")
    else:
        from app.crypto import encrypt_for_user

        try:
            sealed = encrypt_for_user(owner_id, json.dumps(data))
            await db.set_user_github(owner_id, sealed, data.get("user"))
            logger.info("Migrated github_token.json into the owner's users row")
        except Exception as exc:  # never block boot on a token file
            logger.warning("github_token.json migration failed (%s) — left in place", exc)
            return

    try:
        _TOKEN_FILE.rename(_TOKEN_FILE.with_name(_TOKEN_FILE.name + ".migrated"))
    except OSError as exc:
        logger.warning("Could not retire github_token.json (%s)", exc)


async def auto_verify_legacy_users() -> None:
    """Phase 6: accounts predating email verification become verified once.

    One-time, gated by ``.email_verify_backfilled`` in the data dir: on the
    first auth-enabled boot every unverified user predates the feature, so
    the whole set is stamped in one pass. Later boots are a no-op — accounts
    registered after the marker stay gated until they click the emailed link
    (plan §6). Auth-disabled boots skip, so a legacy box that later flips
    ``AUTH_ENABLED`` gets its backfill then.
    """
    if not settings.auth_enabled:
        return

    marker = Path(settings.data_dir) / ".email_verify_backfilled"
    if marker.exists():
        return

    now = datetime.now(timezone.utc).isoformat()
    pending = [u for u in await db.list_users() if not u.get("email_verified_at")]
    for user in pending:
        await db.update_user(user["user_id"], email_verified_at=now)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(now)
    except OSError as exc:
        logger.warning("email-verify backfill marker not written (%s) — will re-run next boot", exc)
    if pending:
        logger.info(
            "Auto-verified %d pre-existing accounts (email-verification backfill)",
            len(pending),
        )


async def backfill_is_completed() -> None:
    """Stamp accounts that already own a resume as profile-complete.

    A resume owner had effectively finished onboarding before the
    ``users.is_completed`` flag existed (plan A-6 decision 3): marking them
    keeps them out of the wizard on next login. No marker file - naturally
    idempotent, runs on every auth-enabled boot so a mid-flow account that
    later gains a resume converges too (the wizard is skipped either way).
    Auth-disabled boots skip; there is no session identity to redirect.
    """
    if not settings.auth_enabled:
        return

    flagged = 0
    for user in await db.list_users():
        if user.get("is_completed"):
            continue
        if await db.user_has_resume(user["user_id"]):
            await db.update_user(user["user_id"], is_completed=True)
            flagged += 1
    if flagged:
        logger.info(
            "Backfilled is_completed for %d resume-owning accounts (onboarding backfill)",
            flagged,
        )


def _move_legacy_uploads(target: str) -> None:
    """One-time move of the flat pre-multi-user upload dirs (§5.5 / plan Step 4).

    ``uploads/avatars/*`` → ``uploads/{target}/avatars/*`` and
    ``uploads/projects/*`` → ``uploads/{target}/projects/*``. Idempotent:
    legacy dirs are gone after the first successful run, and a destination
    name collision keeps the existing per-user file.
    """
    base = Path(settings.data_dir) / "uploads"
    moved = False
    for legacy_name in ("avatars", "projects"):
        src = base / legacy_name
        if not src.is_dir():
            continue
        dst = base / target / legacy_name
        dst.mkdir(parents=True, exist_ok=True)
        for entry in src.iterdir():
            dest_entry = dst / entry.name
            if dest_entry.exists():
                logger.warning(
                    "Legacy upload %s collides with %s — keeping the per-user copy",
                    entry,
                    dest_entry,
                )
                continue
            shutil.move(str(entry), str(dest_entry))
            moved = True
        try:
            src.rmdir()  # only succeeds when empty (collisions leave strays)
        except OSError:
            pass
    if moved:
        logger.info("Moved legacy uploads into uploads/%s/", target)
