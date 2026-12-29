"""Shared test fixtures for Resume Matcher backend tests."""

import copy
import importlib
import os
import sys
from pathlib import Path

# Auth must be OFF for the shared suite (identity tests opt in per-test via
# monkeypatch on settings.auth_enabled). Hard assign — NOT setdefault: the
# deepeval pytest plugin runs autoload_dotenv() BEFORE this conftest, seeding
# AUTH_ENABLED=true from apps/backend/.env while the var is still unset.
# Settings reads the environment at import time (real env beats .env file).
os.environ["AUTH_ENABLED"] = "false"

# Windows: psycopg3's async driver needs add_reader() — only SelectorEventLoop
# has it; the Proactor default would fail every async DB test. Mirrors the
# policy switch in app/main.py (Playwright falls back to its thread renderer
# under Selector loops).
if sys.platform == "win32":
    import asyncio

    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# ---------------------------------------------------------------------------
# PostgreSQL test database (Phase 2.5 hard switch — SQLite is gone)
# ---------------------------------------------------------------------------
# The suite runs against a DEDICATED database on the same server as dev —
# never resume_matcher itself. Keep host + credentials from an explicit
# TEST_DATABASE_URL, else from DATABASE_URL (usually seeded from .env by the
# deepeval plugin), else the dev default — and swap only the database name.
# Forced assign, same rationale as AUTH_ENABLED above.


def _resolve_test_database_url() -> str:
    explicit = os.environ.get("TEST_DATABASE_URL")
    if explicit:
        return explicit
    dev = os.environ.get("DATABASE_URL", "").strip()
    if not dev:
        try:
            for line in (Path(__file__).resolve().parent.parent / ".env").read_text(
                encoding="utf-8"
            ).splitlines():
                line = line.strip()
                if line.startswith("DATABASE_URL="):
                    dev = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
        except OSError:
            dev = ""
    dev = dev or "postgresql+psycopg://resume:resume@127.0.0.1:5432/resume_matcher"
    # SQLAlchemy needs the psycopg3 driver explicitly; bare postgres:// and
    # postgresql:// would resolve to the missing psycopg2 dialect.
    if dev.startswith("postgres://"):
        dev = "postgresql+psycopg://" + dev[len("postgres://"):]
    elif dev.startswith("postgresql://"):
        dev = "postgresql+psycopg://" + dev[len("postgresql://"):]
    head, sep, query = dev.partition("?")
    base = head.rsplit("/", 1)[0]
    return f"{base}/resume_matcher_test{sep}{query}"


os.environ["DATABASE_URL"] = _resolve_test_database_url()

import pytest


# ---------------------------------------------------------------------------
# PostgreSQL lifecycle: ensure schema, empty every table per test, scratch DBs
# ---------------------------------------------------------------------------

_admin_engine = None


def _admin():
    """Maintenance (postgres) engine — used to CREATE/DROP test databases."""
    global _admin_engine
    if _admin_engine is None:
        from sqlalchemy import create_engine
        from sqlalchemy.engine import make_url

        from app.config import settings

        _admin_engine = create_engine(
            make_url(settings.database_url).set(database="postgres"), future=True
        )
    return _admin_engine


def _exec_admin(sql: str, params: dict | None = None) -> None:
    from sqlalchemy import text

    with _admin().connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text(sql), params or {})


@pytest.fixture(scope="session", autouse=True)
def _pg_schema():
    """Create the test database (once) and the current schema.

    Requires a running PostgreSQL — from the repo root:
        docker compose up -d postgres
    """
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    from app.config import settings
    from app.db_engine import init_models_sync, make_sync_engine

    url = make_url(settings.database_url)
    try:
        with _admin().connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": url.database},
            ).scalar()
        if not exists:
            _exec_admin(f'CREATE DATABASE "{url.database}"')
    except Exception as exc:
        pytest.fail(
            "PostgreSQL is not reachable for tests "
            f"({exc.__class__.__name__}: {exc}).\n"
            "Start it from the repo root:  docker compose up -d postgres"
        )
    # NB: pass the settings STRING, not str(URL) — SQLAlchemy's str(URL)
    # masks the password (login would send a literal "***").
    engine = make_sync_engine(settings.database_url)
    try:
        init_models_sync(engine)
    finally:
        engine.dispose()

    yield

    if _admin_engine is not None:
        _admin_engine.dispose()


@pytest.fixture(autouse=True)
def _empty_tables(_pg_schema):
    """Every test starts from empty tables — the fresh-database semantics the
    suite had when each test got its own SQLite file."""
    from sqlalchemy import text

    from app.config import settings
    from app.db_engine import make_sync_engine
    from app.models import Base

    engine = make_sync_engine(settings.database_url)
    try:
        names = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
        if names:
            with engine.begin() as conn:
                # Fail loudly instead of hanging if a stray session holds a lock.
                conn.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
                conn.exec_driver_sql(f"TRUNCATE TABLE {names} RESTART IDENTITY")
        yield
    finally:
        engine.dispose()


@pytest.fixture
def scratch_database():
    """An empty, disposable PostgreSQL database (migration tests build their
    own legacy schemas inside it; dropped with FORCE on teardown)."""
    from uuid import uuid4

    from sqlalchemy.engine import make_url

    from app.config import settings

    name = f"resume_scratch_{uuid4().hex[:12]}"
    _exec_admin(f'CREATE DATABASE "{name}"')
    url = make_url(settings.database_url).set(database=name)
    try:
        # Yield a STRING with the real password — str(URL) would mask it ("***").
        yield url.render_as_string(hide_password=False)
    finally:
        try:
            _exec_admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Sample resume data — full ResumeData-compatible dict
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_resume() -> dict:
    """A realistic resume dict matching the ResumeData schema."""
    return {
        "personalInfo": {
            "name": "Jane Doe",
            "title": "Senior Backend Engineer",
            "email": "jane@example.com",
            "phone": "+1-555-0100",
            "location": "San Francisco, CA",
            "website": "https://janedoe.dev",
            "linkedin": "linkedin.com/in/janedoe",
            "github": "github.com/janedoe",
        },
        "summary": "Backend engineer with 6 years of experience building scalable Python APIs and microservices.",
        "workExperience": [
            {
                "id": 1,
                "title": "Senior Backend Engineer",
                "company": "Acme Corp",
                "location": "San Francisco, CA",
                "years": "Jan 2021 - Present",
                "description": [
                    "Built REST APIs serving 50K requests/day using Python and FastAPI",
                    "Led migration from monolith to microservices architecture",
                    "Mentored 3 junior developers on backend best practices",
                ],
            },
            {
                "id": 2,
                "title": "Software Engineer",
                "company": "StartupCo",
                "location": "New York, NY",
                "years": "Jun 2018 - Dec 2020",
                "description": [
                    "Developed payment processing system handling $2M monthly",
                    "Wrote unit and integration tests improving coverage from 40% to 85%",
                ],
            },
        ],
        "education": [
            {
                "id": 1,
                "institution": "MIT",
                "degree": "B.S. Computer Science",
                "years": "2014 - 2018",
                "description": "Graduated with honors, Dean's List",
            }
        ],
        "personalProjects": [
            {
                "id": 1,
                "name": "OpenAPI Generator",
                "role": "Creator & Maintainer",
                "years": "Mar 2021 - Present",
                "description": [
                    "CLI tool generating API clients from OpenAPI specs",
                    "500+ GitHub stars, used by 30+ companies",
                ],
            }
        ],
        "additional": {
            "technicalSkills": ["Python", "FastAPI", "Docker", "AWS", "PostgreSQL", "Redis"],
            "languages": ["English (Native)", "Spanish (Conversational)"],
            "certificationsTraining": ["AWS Solutions Architect Associate"],
            "awards": ["Employee of the Year 2022"],
        },
        "customSections": {},
        "sectionMeta": [],
    }


@pytest.fixture
def sample_resume_copy(sample_resume) -> dict:
    """Deep copy of sample_resume for mutation-safe tests."""
    return copy.deepcopy(sample_resume)


# ---------------------------------------------------------------------------
# Job-related fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_job_keywords() -> dict:
    """Extracted job keywords matching the LLM output format."""
    return {
        "required_skills": ["Python", "FastAPI", "Docker", "Kubernetes"],
        "preferred_skills": ["AWS", "Terraform", "GraphQL"],
        "experience_requirements": ["5+ years backend development"],
        "education_requirements": ["Bachelor's in CS or equivalent"],
        "key_responsibilities": [
            "Design and build scalable APIs",
            "Lead technical architecture decisions",
        ],
        "keywords": ["microservices", "CI/CD", "agile", "REST API"],
        "experience_years": 5,
        "seniority_level": "senior",
    }


@pytest.fixture
def sample_job_description() -> str:
    """A realistic job description text."""
    return (
        "Senior Backend Engineer at TechCorp\n\n"
        "We are looking for a Senior Backend Engineer to join our platform team. "
        "You will design and build scalable APIs using Python and FastAPI. "
        "Experience with Docker, Kubernetes, and AWS is required. "
        "Terraform and GraphQL experience is a plus.\n\n"
        "Requirements:\n"
        "- 5+ years backend development experience\n"
        "- Strong Python skills with FastAPI or similar frameworks\n"
        "- Experience with microservices architecture\n"
        "- Familiarity with CI/CD pipelines and agile methodologies\n"
        "- Bachelor's degree in CS or equivalent\n"
    )


# ---------------------------------------------------------------------------
# Master resume — used for alignment validation
# ---------------------------------------------------------------------------

@pytest.fixture
def master_resume(sample_resume) -> dict:
    """Master resume (source of truth) — same as sample_resume by default."""
    return copy.deepcopy(sample_resume)


# ---------------------------------------------------------------------------
# ResumeChange fixtures for diff-based tests
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_changes():
    """A set of ResumeChange dicts covering all action types."""
    from app.schemas.models import ResumeChange

    return [
        ResumeChange(
            path="summary",
            action="replace",
            original="Backend engineer with 6 years of experience building scalable Python APIs and microservices.",
            value="Senior backend engineer with 6 years building scalable Python APIs, microservices, and cloud infrastructure on AWS.",
            reason="Added cloud/AWS keywords from JD",
        ),
        ResumeChange(
            path="workExperience[0].description[0]",
            action="replace",
            original="Built REST APIs serving 50K requests/day using Python and FastAPI",
            value="Designed and built REST APIs serving 50K requests/day using Python, FastAPI, and Docker",
            reason="Added Docker keyword from JD",
        ),
        ResumeChange(
            path="workExperience[0].description",
            action="append",
            original=None,
            value="Implemented CI/CD pipelines with GitHub Actions reducing deploy time by 40%",
            reason="Added CI/CD keyword from JD",
        ),
        ResumeChange(
            path="additional.technicalSkills",
            action="reorder",
            original=None,
            value=["Python", "FastAPI", "Docker", "AWS", "PostgreSQL", "Redis"],
            reason="Already in good order, no change needed",
        ),
    ]


# ---------------------------------------------------------------------------
# Isolated database — swap the global TinyDB singleton for a temp-file DB
# ---------------------------------------------------------------------------

@pytest.fixture
async def isolated_db(tmp_path, monkeypatch):
    """Replace the global ``db`` singleton with a test-database-backed facade
    across ``app.database`` and every router module that imported it.

    Lets endpoint / e2e tests run against a REAL (but isolated) database instead
    of a MagicMock, so persistence, the master-resume invariant, and CRUD are
    actually exercised — without touching the developer's database. Each test
    gets a fresh ``Database`` instance (own pools) on the shared
    ``resume_matcher_test`` database; the autouse ``_empty_tables`` fixture
    guarantees empty tables (Phase 2.5 replaced per-test SQLite files with
    PostgreSQL truncate-based isolation).
    """
    import app.database as database_module
    from app.database import Database

    test_db = Database()
    monkeypatch.setattr(database_module, "db", test_db)
    for router_name in (
        "resumes",
        "jobs",
        "enrichment",
        "config",
        "health",
        "applications",
        "chat",
        "companies",
        "contacts",
        "resume_wizard",
        "profile",
        "email",
        "interview_practice",
    ):
        try:
            module = importlib.import_module(f"app.routers.{router_name}")
        except ModuleNotFoundError:
            continue
        if hasattr(module, "db"):
            monkeypatch.setattr(module, "db", test_db)
    # The career-graph service binds its own ``db`` at import time; seed flows
    # from any router end up here, so it must share the isolated DB too.
    import app.services.career_graph as career_graph_module

    monkeypatch.setattr(career_graph_module, "db", test_db)
    # Same for the career-profile service (skill ROI / advice / suggestions).
    import app.services.career_profile as career_profile_module

    monkeypatch.setattr(career_profile_module, "db", test_db)
    # Same for the job-scraper service (profile-driven search engine).
    import app.services.job_scraper as job_scraper_module

    monkeypatch.setattr(job_scraper_module, "db", test_db)
    # Chat services import db directly
    import app.services.chat_tools as chat_tools_module

    monkeypatch.setattr(chat_tools_module, "db", test_db)
    import app.services.chat_engine as chat_engine_module

    monkeypatch.setattr(chat_engine_module, "db", test_db)
    import app.services.chat_audit as chat_audit_module

    monkeypatch.setattr(chat_audit_module, "db", test_db)
    # Gateway's audit/compare classifiers call db.list_resumes directly.
    import app.services.chat_gateway as chat_gateway_module

    monkeypatch.setattr(chat_gateway_module, "db", test_db)
    # The auth package binds db at module import (guard, sessions, router,
    # Google OAuth, owner backfill) — same treatment.
    for auth_module_name in (
        "app.auth.deps",
        "app.auth.sessions",
        "app.auth.router",
        "app.auth.google_oauth",
        "app.auth.backfill",
    ):
        auth_module = importlib.import_module(auth_module_name)
        if hasattr(auth_module, "db"):
            monkeypatch.setattr(auth_module, "db", test_db)
    try:
        yield test_db
    finally:
        await test_db.close()


@pytest.fixture
async def isolated_career_db(isolated_db, monkeypatch):
    """Point the career service at the isolated DB and drop its caches.

    ``app.services.career_profile`` and ``app.services.career_graph`` bind
    their own ``db`` references at import time, and the memory/insights
    caches are keyed on a fingerprint of the database rows, so without this
    the services would keep reading (and caching) cross-test data from a
    previous isolation scope.
    """
    import app.services.career_graph as career_graph_module
    import app.services.career_profile as career_profile_module

    monkeypatch.setattr(career_graph_module, "db", isolated_db)
    monkeypatch.setattr(career_profile_module, "db", isolated_db)
    career_profile_module._career_memory_cache = None
    career_profile_module._career_memory_stamp = None
    career_profile_module._insights_cache = None
    return isolated_db


# ---------------------------------------------------------------------------
# Auth test environment (auth plan §11): flag ON + fresh limiter windows
# ---------------------------------------------------------------------------


@pytest.fixture
def auth_env(monkeypatch):
    """AUTH_ENABLED=True with clean in-memory attempt windows.

    The suite default is AUTH off (header of this file); auth tests opt in
    per-test and must not inherit another test's rate-limit counters.
    """
    from app.auth import rate_limit
    from app.config import settings

    monkeypatch.setattr(settings, "auth_enabled", True)
    # Access tokens are JWTs — tests need a sign/verify key (any stable value).
    monkeypatch.setattr(settings, "auth_jwt_secret", "test-jwt-secret-0123456789abcdef0123456789abcdef")
    monkeypatch.setattr(settings, "auth_token_grace_s", 5)
    rate_limit.reset_all()
    yield
    rate_limit.reset_all()


@pytest.fixture
async def auth_client(isolated_db, auth_env):
    """ASGI client against the real app: isolated DB, auth enabled."""
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
