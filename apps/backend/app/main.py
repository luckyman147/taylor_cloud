"""FastAPI application entry point."""

import asyncio
import logging
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI

# Windows event loop: psycopg3's async driver needs add_reader(), which only
# SelectorEventLoop provides (the Proactor default cannot). Playwright's
# subprocesses need Proactor — app/pdf.py handles that by falling back to a
# per-request renderer that builds its own Proactor loop inside a worker
# thread (see _loop_supports_subprocess / _render_resume_pdf_sync).
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logger = logging.getLogger(__name__)
from fastapi import Depends
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.auth.context import clear_current_user
from app.auth.deps import require_user
from app.auth.router import router as auth_router
from app.config import settings
from app.database import db
from app.pdf import close_pdf_renderer, init_pdf_renderer
from app.routers import (
    applications_router,
    avatar_router,
    chat_router,
    companies_router,
    config_router,
    contacts_router,
    email_router,
    email_accounts_router,
    enrichment_router,
    eval_router,
    github_router,
    health_router,
    interview_practice_router,
    job_intel_router,
    jobs_router,
    job_scraper_router,
    linkedin_router,
    mcp_router,
    profile_router,
    resume_wizard_router,
    resumes_router,
)


def _configure_application_logging() -> None:
    """Set application log level from configuration."""
    numeric_level = getattr(logging, settings.log_level, logging.INFO)
    logging.getLogger("app").setLevel(numeric_level)


_configure_application_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    # Startup
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    # Access tokens are HS256 JWTs (auth plan §4.1) — no secret, no sessions.
    # Fail fast instead of booting an app that would mint unverifiable cookies.
    if settings.auth_enabled and len(settings.auth_jwt_secret or "") < 32:
        raise RuntimeError(
            "AUTH_JWT_SECRET must be >= 32 chars when AUTH_ENABLED=true "
            '(generate: python -c "import secrets;print(secrets.token_urlsafe(48))") '
            "— the same value must be set in apps/frontend/.env"
        )
    # Postgres must be reachable before any migration/seed touches the DB.
    # Fail fast with an actionable message instead of a stack trace from
    # deep inside SQLAlchemy.
    from sqlalchemy import text as _sql_text

    from app.db_engine import make_sync_engine as _make_sync_engine

    _probe_engine = _make_sync_engine(settings.database_url)
    try:
        with _probe_engine.connect() as _probe_conn:
            _probe_conn.execute(_sql_text("SELECT 1"))
    except Exception as exc:
        raise RuntimeError(
            f"Cannot reach PostgreSQL at DATABASE_URL ({exc}). "
            "Start it with: docker compose up -d postgres"
        ) from exc
    finally:
        _probe_engine.dispose()

    # Import a legacy TinyDB database into PostgreSQL if present (idempotent).
    # Fail-fast on error: starting with an empty DB would look like data loss.
    from app.scripts.migrate_tinydb_to_pg import migrate as migrate_tinydb

    result = await migrate_tinydb()
    if result.get("status") == "migrated":
        logger.info("Startup data migration: %s", result)
    # Fold any legacy plaintext API keys into the encrypted store (idempotent,
    # non-clobbering), then strip them from config.json.
    from app.config import migrate_legacy_keys

    migrate_legacy_keys()

    # One-time owner provisioning (multi-user auth plan §5.5, step 1), then
    # claim legacy NULL/'local' rows + flat upload dirs for their owner
    # (step 2 — idempotent, auth-enabled boots only), then re-seal legacy
    # master-KEK api_keys ciphertexts under the owners' per-user DEKs
    # (step 3 — idempotent, auth-enabled boots only), then fold the legacy
    # plaintext GitHub token file into the owner's users row (plan §7 —
    # one-time, auth-enabled boots only), then stamp pre-existing accounts
    # as email-verified so the Phase 6 gate only hits new signups (plan §6 —
    # one-time, auth-enabled boots only), then stamp resume-owning accounts
    # as profile-complete so the onboarding redirect never re-sends them to
    # the wizard (plan A-6 decision 3).
    from app.auth.backfill import (
        auto_verify_legacy_users,
        backfill_is_completed,
        ensure_owner_user,
        migrate_github_token_file,
        reencrypt_api_keys_to_deks,
        stamp_user_rows,
    )

    await ensure_owner_user()
    await stamp_user_rows()
    await reencrypt_api_keys_to_deks()
    await migrate_github_token_file()
    await auto_verify_legacy_users()
    await backfill_is_completed()

    # Build RAG index (embed any unembedded records)
    if settings.rag_enabled:
        try:
            from app.services.rag import startup_index
            await startup_index()
        except Exception as e:
            logger.warning("RAG startup indexing failed: %s", e)

    # Validate tool system — ensures registry and catalog are synchronized
    try:
        from app.tools.registry import validate_tool_system
        validate_tool_system()
    except Exception as e:
        logger.error("Tool system validation failed: %s", e)
        raise

    # PDF renderer uses lazy initialization - will initialize on first use
    # await init_pdf_renderer()
    yield
    # Shutdown - wrap each cleanup in try-except to ensure all resources are released
    try:
        await close_pdf_renderer()
    except Exception as e:
        logger.error(f"Error closing PDF renderer: {e}")

    try:
        await db.close()
    except Exception as e:
        logger.error(f"Error closing database: {e}")


app = FastAPI(
    title="Taylor API",
    description="AI-powered resume tailoring for job descriptions",
    version=__version__,
    lifespan=lifespan,
)


class _ClearUserScope:
    """Post-request identity reset (auth plan §8).

    ``require_user`` binds the ContextVar on entry and overwrites it at the
    *next* request's entry — nothing cleared it after a response, so the last
    request's identity leaked into whatever ran next in the same context
    (background work, test tasks calling the facade directly saw a stale
    scope). Outermost middleware: the identity lives exactly inside one
    ``await self.app(...)`` — including streamed responses and background
    tasks, which complete before that returns.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        try:
            await self.app(scope, receive, send)
        finally:
            clear_current_user()


_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class _OriginCheck:
    """Server-side Origin check on mutating requests (auth plan §4.4).

    CSRF defense layered on top of the ``SameSite=Lax`` session cookies:
    browsers always attach ``Origin`` (and ``Sec-Fetch-Site``) to
    state-changing fetches, so a cross-site page cannot ride the victim's
    cookies through this middleware. Requests with *no* ``Origin`` header
    (curl, server-to-server, tests, the Next.js proxy's own fetches) pass —
    only browsers send ``Origin``, and only browsers carry ambient cookies.
    ``AUTH_ENABLED=false`` skips the check entirely so the legacy suite and
    single-user dev keep byte-for-byte behavior.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http"
            or not settings.auth_enabled
            or scope.get("method") not in _MUTATING_METHODS
        ):
            await self.app(scope, receive, send)
            return

        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", ())
        }
        allowed = True
        origin = headers.get("origin")
        if origin is not None and origin not in settings.effective_cors_origins:
            # Same-host origin (e.g. this app's own /docs Swagger UI) is
            # first-party by definition — allow it.
            host = headers.get("host", "")
            allowed = origin.rstrip("/") == f"{scope.get('scheme', 'http')}://{host}"
        if allowed and headers.get("sec-fetch-site") == "cross-site":
            allowed = False

        if allowed:
            await self.app(scope, receive, send)
            return

        body = b'{"detail": "Origin not allowed"}'
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


# CORS middleware - origins configurable via CORS_ORIGINS env var
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.effective_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# CSRF (auth plan §4.4): reject cross-site mutating requests before they
# reach a route handler. Added after CORS but before _ClearUserScope so the
# scope-clear stays outermost.
app.add_middleware(_OriginCheck)

# Outermost (last added runs first): clear the per-request identity after
# every response so it can never outlive the request that set it.
app.add_middleware(_ClearUserScope)

# Include routers — one auth seam: every router mounts behind require_user
# (multi-user auth plan §4.3). Path-level exceptions (/auth/*, GET /health)
# are resolved inside the guard, so this list stays uniform.
_auth_guard = [Depends(require_user)]
app.include_router(auth_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(health_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(config_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(resumes_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(jobs_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(enrichment_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(applications_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(avatar_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(companies_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(contacts_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(resume_wizard_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(mcp_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(job_scraper_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(linkedin_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(github_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(profile_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(job_intel_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(email_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(email_accounts_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(interview_practice_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(chat_router, prefix="/api/v1", dependencies=_auth_guard)
app.include_router(eval_router, prefix="/api/v1", dependencies=_auth_guard)


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "name": "Taylor API",
        "version": __version__,
        "docs": "/docs",
    }


def main():
    """Entry point for the project.scripts console script."""
    import uvicorn

    kwargs: dict = {}
    if not settings.reload:
        # Windows: uvicorn's default loop factory hardcodes ProactorEventLoop
        # for in-process runs (uvicorn/loops/asyncio.py), which psycopg3's
        # async driver rejects. loop="none" defers to the event-loop policy
        # this module set at import (Selector on Windows). With reload=True we
        # must NOT pass it: uvicorn's reloader child runs with
        # use_subprocess=True, which already selects the Selector loop, and
        # forwarding loop="none" would flip the child back to Proactor.
        kwargs["loop"] = "none"

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        **kwargs,
    )


if __name__ == "__main__":
    main()
