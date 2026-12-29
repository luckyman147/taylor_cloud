"""SQLAlchemy (PostgreSQL) data layer for Resume Matcher.

This is a behavior-preserving replacement for the original TinyDB wrapper. The
``Database`` facade keeps the same method names/signatures and returns **plain
dicts** (never ORM rows), so the ~50 call sites only needed ``await`` added.

Two engines back one PostgreSQL database (``DATABASE_URL``):
- an **async** engine (``postgresql+psycopg``) for the document tables and
  applications;
- a **sync** engine for the encrypted ``api_keys`` table, which is read on the
  synchronous LLM hot path (``get_llm_config`` → ``resolve_api_key``).
"""

import asyncio
import hashlib
import json
import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.db_engine import init_models_sync, make_async_engine, make_sync_engine
import app.db_scoping  # noqa: F401  — registers the §6.1 do_orm_execute scoping listener
from app.auth.context import get_user_id
from app.db_scoping import SCOPED_MODELS
from app.models import (
    ApiKey,
    Application,
    AuthEvent,
    AuthState,
    CareerAchievement,
    CareerCertification,
    CareerEducation,
    CareerEntrySkill,
    CareerProfile,
    CareerProject,
    CareerSkill,
    Company,
    Contact,
    ChatMemory,
    ChatMessage,
    ChatThread,
    Identity,
    Improvement,
    Job,
    LinkedInSession,
    PendingAction,
    PracticeSession,
    RecoveryCode,
    RefreshToken,
    Resume,
    SentEmail,
    EmailAccount,
    SkillResource,
    User,
    UserKey,
    UserSession,
    UserSetting,
)

logger = logging.getLogger(__name__)

# Columns that are first-class on the jobs table; everything else the pipeline
# attaches dynamically is stored in ``metadata_json`` (see Job model).
_JOB_CORE_FIELDS = frozenset({"job_id", "content", "resume_id", "created_at"})

# Application status columns (stable keys, decoupled from i18n labels).
APPLICATION_STATUSES: tuple[str, ...] = (
    "saved",
    "applied",
    "no_response",
    "response",
    "interview",
    "accepted",
    "rejected",
)


def _now() -> str:
    """Current UTC time as an ISO-8601 string (TinyDB-era format)."""
    return datetime.now(timezone.utc).isoformat()


# Sentinel for "field not provided" in update_user (None means "clear it").
_UNSET = object()


class Database:
    """Async SQLAlchemy facade for resume matcher data."""

    # Serializes concurrent master-resume promotion. Stays the *primary*
    # mechanism for the single-master invariant (the partial unique index is a
    # storage-level backstop).
    _master_resume_lock = asyncio.Lock()

    def __init__(self, database_url: str | None = None):
        self.database_url = database_url or settings.database_url
        self._async_engine = None
        self._async_session_factory: async_sessionmaker[AsyncSession] | None = None
        self._sync_engine = None
        self._sync_session_factory: sessionmaker[Session] | None = None
        self._initialized = False

    # -- engine / session plumbing ------------------------------------------

    def _ensure_initialized(self) -> None:
        """Create engines and tables once (idempotent).

        Tables are created via the **sync** engine so both the sync (api_keys)
        and async (docs) paths see them immediately, without needing an event
        loop. Both engines point at the same PostgreSQL database.
        """
        if self._initialized:
            return
        self._sync_engine = make_sync_engine(self.database_url)
        self._sync_session_factory = sessionmaker(self._sync_engine, expire_on_commit=False)
        init_models_sync(self._sync_engine)
        self._async_engine = make_async_engine(self.database_url)
        self._async_session_factory = async_sessionmaker(
            self._async_engine, expire_on_commit=False
        )
        self._initialized = True

    @property
    def _session(self) -> async_sessionmaker[AsyncSession]:
        self._ensure_initialized()
        assert self._async_session_factory is not None
        return self._async_session_factory

    @property
    def _sync(self) -> sessionmaker[Session]:
        self._ensure_initialized()
        assert self._sync_session_factory is not None
        return self._sync_session_factory

    async def close(self) -> None:
        """Dispose engines and release file handles."""
        if self._async_engine is not None:
            await self._async_engine.dispose()
            self._async_engine = None
            self._async_session_factory = None
        if self._sync_engine is not None:
            self._sync_engine.dispose()
            self._sync_engine = None
            self._sync_session_factory = None
        self._initialized = False

    # -- row -> dict converters ---------------------------------------------

    @staticmethod
    def _resume_to_dict(row: Resume) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "resume_id": row.resume_id,
            "user_id": row.user_id,
            "content": row.content,
            "content_type": row.content_type,
            "filename": row.filename,
            "is_master": row.is_master,
            "parent_id": row.parent_id,
            "processed_data": row.processed_data,
            "processing_status": row.processing_status,
            "cover_letter": row.cover_letter,
            "outreach_message": row.outreach_message,
            "interview_prep": row.interview_prep,
            "title": row.title,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
        # Preserve TinyDB absence semantics: omit the key entirely when None.
        if row.original_markdown is not None:
            doc["original_markdown"] = row.original_markdown
        # Flatten dynamic fields from metadata_json (mirrors _job_to_dict),
        # never overriding first-class columns.
        meta = row.metadata_json or {}
        if isinstance(meta, dict):
            for key, value in meta.items():
                doc.setdefault(key, value)
        return doc

    @staticmethod
    def _job_to_dict(row: Job) -> dict[str, Any]:
        doc: dict[str, Any] = {
            "job_id": row.job_id,
            "content": row.content,
            "resume_id": row.resume_id,
            "created_at": row.created_at,
        }
        meta = row.metadata_json or {}
        if isinstance(meta, dict):
            doc.update(meta)  # flatten dynamic fields to top level
        return doc

    @staticmethod
    def _improvement_to_dict(row: Improvement) -> dict[str, Any]:
        return {
            "request_id": row.request_id,
            "original_resume_id": row.original_resume_id,
            "tailored_resume_id": row.tailored_resume_id,
            "job_id": row.job_id,
            "improvements": row.improvements,
            "created_at": row.created_at,
        }

    @staticmethod
    def _application_to_dict(row: Application) -> dict[str, Any]:
        return {
            "application_id": row.application_id,
            "job_id": row.job_id,
            "resume_id": row.resume_id,
            "master_resume_id": row.master_resume_id,
            "status": row.status,
            "company": row.company,
            "role": row.role,
            "applied_at": row.applied_at,
            "notes": row.notes,
            "rejection_reason": row.rejection_reason,
            "interview_rounds": row.interview_rounds,
            "position": row.position,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _company_to_dict(row: Company) -> dict[str, Any]:
        return {
            "company_id": row.company_id,
            "name": row.name,
            "email": row.email,
            "phone": row.phone,
            "address": row.address,
            "city": row.city,
            "country": row.country,
            "website": row.website,
            "company_size": row.company_size,
            "company_type": row.company_type,
            "linkedin_url": row.linkedin_url,
            "industry": row.industry,
            "status": row.status,
            "year_founded": row.year_founded,
            "description": row.description,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _contact_to_dict(row: Contact) -> dict[str, Any]:
        return {
            "contact_id": row.contact_id,
            "name": row.name,
            "email": row.email,
            "company": row.company,
            "location": row.location,
            "goal": row.goal,
            "status": row.status,
            "relationship": row.relationship,
            "follow_up_date": row.follow_up_date,
            "description": row.description,
            "linkedin_url": row.linkedin_url,
            "website_url": row.website_url,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _sent_email_to_dict(row: SentEmail) -> dict[str, Any]:
        try:
            attachments = json.loads(row.attachments_json or "[]")
        except (json.JSONDecodeError, TypeError):
            attachments = []
        return {
            "log_id": row.log_id,
            "company_id": row.company_id,
            "company_name": row.company_name,
            "recipient_email": row.recipient_email,
            "subject": row.subject,
            "body": row.body,
            "attachments": attachments,
            "sent_at": row.sent_at,
        }

    @staticmethod
    def _practice_session_to_dict(row: PracticeSession) -> dict[str, Any]:
        try:
            feedback = json.loads(row.feedback_json or "{}")
        except (json.JSONDecodeError, TypeError):
            feedback = {}
        return {
            "session_id": row.session_id,
            "scenario_id": row.scenario_id,
            "scenario_title": row.scenario_title,
            "scenario_description": row.scenario_description,
            "duration_minutes": row.duration_minutes,
            "answer": row.answer,
            "score": row.score,
            "level": row.level,
            "feedback": feedback,
            "created_at": row.created_at,
        }

    @staticmethod
    def _career_profile_to_dict(row: CareerProfile) -> dict[str, Any]:
        return {
            "profile_id": row.profile_id,
            "name": row.name,
            "title": row.title,
            "email": row.email,
            "phone": row.phone,
            "location": row.location,
            "website": row.website,
            "linkedin": row.linkedin,
            "github": row.github,
            "summary": row.summary,
            "career_goals": row.career_goals,
            "target_roles": row.target_roles,
            "target_locations": row.target_locations,
            "target_salary_min": row.target_salary_min,
            "target_salary_max": row.target_salary_max,
            "work_experience": row.work_experience or [],
            "languages": row.languages or [],
            "awards": row.awards or [],
            "source_resume_id": row.source_resume_id,
            "source_resume_title": row.source_resume_title,
            "avatar": row.avatar,
            "email_signature": row.email_signature,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _career_skill_to_dict(row: CareerSkill) -> dict[str, Any]:
        return {
            "skill_id": row.skill_id,
            "user_id": row.user_id,
            "name": row.name,
            "category": row.category,
            "proficiency": row.proficiency,
            "years_experience": row.years_experience,
            "last_used": row.last_used,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _career_certification_to_dict(row: CareerCertification) -> dict[str, Any]:
        return {
            "certification_id": row.certification_id,
            "name": row.name,
            "issuer": row.issuer,
            "date_obtained": row.date_obtained,
            "url": row.url,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _career_education_to_dict(row: CareerEducation) -> dict[str, Any]:
        return {
            "education_id": row.education_id,
            "institution": row.institution,
            "degree": row.degree,
            "years": row.years,
            "description": row.description,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _career_project_to_dict(row: CareerProject) -> dict[str, Any]:
        return {
            "project_id": row.project_id,
            "name": row.name,
            "role": row.role,
            "years": row.years,
            "github": row.github,
            "website": row.website,
            "description": row.description or [],
            "languages": row.languages or [],
            "readme": row.readme,
            "status": row.status or "completed",
            "attachments": row.attachments or [],
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _career_achievement_to_dict(row: CareerAchievement) -> dict[str, Any]:
        return {
            "achievement_id": row.achievement_id,
            "title": row.title,
            "description": row.description,
            "date": row.date,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _career_entry_skill_to_dict(row: CareerEntrySkill) -> dict[str, Any]:
        return {
            "entry_id": row.entry_id,
            "entry_type": row.entry_type,
            "entry_key": row.entry_key,
            "skill_name": row.skill_name,
            "created_at": row.created_at,
        }

    def _scraped_job_to_dict(self, row: Any) -> dict[str, Any]:
        return {
            "job_id": row.job_id,
            "user_id": row.user_id,
            "search_id": row.search_id,
            "resume_id": row.resume_id,
            "title": row.title,
            "company": row.company,
            "location": row.location,
            "url": row.url,
            "source": row.source,
            "description": row.description,
            "posted_date": row.posted_date,
            "relevance_score": row.relevance_score,
            "remote": row.remote,
            "easy_apply": row.easy_apply,
            "job_type": row.job_type,
            "experience_level": row.experience_level,
            "salary": row.salary,
            "languages": row.languages,
            "applied": row.applied,
            "applied_resume_id": row.applied_resume_id,
            "archived": row.archived,
            "embedding": row.embedding,
            "metadata": json.loads(row.metadata_json) if row.metadata_json else None,
            "created_at": row.created_at,
        }

    # -- Resume operations --------------------------------------------------

    async def create_resume(
        self,
        content: str,
        content_type: str = "md",
        filename: str | None = None,
        is_master: bool = False,
        parent_id: str | None = None,
        processed_data: dict[str, Any] | None = None,
        processing_status: str = "pending",
        cover_letter: str | None = None,
        outreach_message: str | None = None,
        title: str | None = None,
        original_markdown: str | None = None,
        interview_prep: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a new resume entry.

        processing_status: "pending", "processing", "ready", "failed"
        ``metadata`` holds dynamic per-resume fields (e.g. ``template_settings``)
        and is flattened to top-level keys on read.
        """
        resume_id = str(uuid4())
        now = _now()
        async with self._session() as session:
            session.add(
                Resume(
                    resume_id=resume_id,
                    content=content,
                    content_type=content_type,
                    filename=filename,
                    is_master=is_master,
                    parent_id=parent_id,
                    processed_data=processed_data,
                    processing_status=processing_status,
                    cover_letter=cover_letter,
                    outreach_message=outreach_message,
                    interview_prep=interview_prep,
                    title=title,
                    original_markdown=original_markdown,
                    metadata_json=metadata or {},
                    created_at=now,
                    updated_at=now,
                )
            )
            await session.commit()

        doc: dict[str, Any] = {
            "resume_id": resume_id,
            "content": content,
            "content_type": content_type,
            "filename": filename,
            "is_master": is_master,
            "parent_id": parent_id,
            "processed_data": processed_data,
            "processing_status": processing_status,
            "cover_letter": cover_letter,
            "outreach_message": outreach_message,
            "interview_prep": interview_prep,
            "title": title,
            "created_at": now,
            "updated_at": now,
        }
        if original_markdown is not None:
            doc["original_markdown"] = original_markdown
        return doc

    async def create_resume_atomic_master(
        self,
        content: str,
        content_type: str = "md",
        filename: str | None = None,
        processed_data: dict[str, Any] | None = None,
        processing_status: str = "pending",
        cover_letter: str | None = None,
        outreach_message: str | None = None,
        original_markdown: str | None = None,
        title: str | None = None,
        interview_prep: str | None = None,
        as_master: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a new resume with atomic master assignment.

        Multi-master model: when ``as_master`` is True the resume is always
        created as a master (no demotion of existing masters). Otherwise the
        first resume auto-becomes master; if the current master is stuck
        ``failed``/``processing`` it is demoted so this upload can take over.
        Uses an asyncio.Lock to prevent race conditions when multiple uploads
        happen concurrently.
        """
        async with self._master_resume_lock:
            if as_master:
                is_master = True
            else:
                current_master = await self.get_master_resume()
                is_master = current_master is None

                # Recovery: if the current master is stuck failed/processing,
                # demote it so this upload can become the new master.
                if current_master and current_master.get("processing_status") in (
                    "failed",
                    "processing",
                ):
                    async with self._session() as session:
                        row = await session.get(Resume, current_master["resume_id"])
                        if row is not None:
                            row.is_master = False
                            await session.commit()
                    is_master = True

            return await self.create_resume(
                content=content,
                content_type=content_type,
                filename=filename,
                is_master=is_master,
                processed_data=processed_data,
                processing_status=processing_status,
                cover_letter=cover_letter,
                outreach_message=outreach_message,
                interview_prep=interview_prep,
                original_markdown=original_markdown,
                title=title,
                metadata=metadata,
            )

    async def get_resume(self, resume_id: str) -> dict[str, Any] | None:
        """Get resume by ID."""
        async with self._session() as session:
            row = await session.get(Resume, resume_id)
            return self._resume_to_dict(row) if row else None

    async def get_master_resume(self) -> dict[str, Any] | None:
        """Get the master resume if exists."""
        async with self._session() as session:
            result = await session.execute(
                select(Resume).where(Resume.is_master.is_(True))
            )
            row = result.scalars().first()
            return self._resume_to_dict(row) if row else None

    async def update_resume(self, resume_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        """Update resume by ID.

        ``metadata`` / ``metadata_json`` dicts are merged into the existing
        metadata map (never replaced wholesale) so dynamic per-resume fields
        like ``template_settings`` round-trip through ``get_resume``.

        Raises:
            ValueError: If resume not found.
        """
        async with self._session() as session:
            row = await session.get(Resume, resume_id)
            if row is None:
                raise ValueError(f"Resume not found: {resume_id}")
            for key, value in updates.items():
                if key in ("metadata", "metadata_json") and isinstance(value, dict):
                    meta = dict(row.metadata_json or {})
                    meta.update(value)
                    row.metadata_json = meta
                elif hasattr(row, key):
                    setattr(row, key, value)
                else:
                    logger.warning("Ignoring unknown resume field on update: %s", key)
            row.updated_at = _now()
            await session.commit()
            return self._resume_to_dict(row)

    async def delete_resume(self, resume_id: str) -> bool:
        """Delete resume by ID."""
        async with self._session() as session:
            row = await session.get(Resume, resume_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def list_resumes(self) -> list[dict[str, Any]]:
        """List all resumes."""
        async with self._session() as session:
            result = await session.execute(select(Resume).order_by(Resume.created_at))
            return [self._resume_to_dict(row) for row in result.scalars().all()]

    async def set_master_resume(self, resume_id: str) -> bool:
        """Set a resume as master (no unsetting of other masters).

        Multi-master model: this is a promote-only helper; other masters keep
        their flag. Returns False if the resume doesn't exist.
        """
        async with self._session() as session:
            target = await session.get(Resume, resume_id)
            if target is None:
                logger.warning("Cannot set master: resume %s not found", resume_id)
                return False

            target.is_master = True
            await session.commit()
            return True

    # -- Job operations -----------------------------------------------------

    async def create_job(
        self,
        content: str,
        resume_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a new job description entry.

        Structured fields (title, company, location, url, source, ...) are
        stored in ``metadata_json`` and flatten to top-level keys on read.
        """
        job_id = str(uuid4())
        now = _now()
        async with self._session() as session:
            session.add(
                Job(
                    job_id=job_id,
                    content=content,
                    resume_id=resume_id,
                    created_at=now,
                    metadata_json=dict(metadata or {}),
                )
            )
            await session.commit()
        return {
            "job_id": job_id,
            "content": content,
            "resume_id": resume_id,
            "created_at": now,
        }

    async def list_jobs(
        self,
        source: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List jobs newest-first with structured fields flattened.

        ``limit`` is capped at 200. ``source`` filters on the flattened
        ``metadata_json.source`` value (JSON attributes filter).
        """
        limit = max(1, min(int(limit), 200))
        async with self._session() as session:
            stmt = select(Job).order_by(Job.created_at.desc()).limit(limit)
            if source:
                stmt = stmt.where(Job.metadata_json["source"].as_string() == source)
            result = await session.execute(stmt)
            return [self._job_to_dict(row) for row in result.scalars().all()]

    async def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Get job by ID (dynamic fields flattened to top level)."""
        async with self._session() as session:
            row = await session.get(Job, job_id)
            return self._job_to_dict(row) if row else None

    async def update_job(
        self, job_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update a job by ID.

        Core columns are set directly; every other key is merged into
        ``metadata_json`` so dynamic pipeline fields (``preview_hash``,
        ``job_keywords``, ``company``/``role``, …) round-trip through
        ``get_job`` as top-level keys.
        """
        async with self._session() as session:
            row = await session.get(Job, job_id)
            if row is None:
                return None
            meta = dict(row.metadata_json or {})
            for key, value in updates.items():
                if key in _JOB_CORE_FIELDS:
                    setattr(row, key, value)
                else:
                    meta[key] = value
            # Reassign so SQLAlchemy detects the JSON mutation.
            row.metadata_json = meta
            await session.commit()
            return self._job_to_dict(row)

    async def delete_job(self, job_id: str) -> bool:
        """Delete a job by ID (used to clean up an orphaned manual-add job)."""
        async with self._session() as session:
            row = await session.get(Job, job_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    # -- Improvement operations ---------------------------------------------

    async def create_improvement(
        self,
        original_resume_id: str,
        tailored_resume_id: str,
        job_id: str,
        improvements: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Create an improvement result entry."""
        request_id = str(uuid4())
        now = _now()
        async with self._session() as session:
            session.add(
                Improvement(
                    request_id=request_id,
                    original_resume_id=original_resume_id,
                    tailored_resume_id=tailored_resume_id,
                    job_id=job_id,
                    improvements=improvements,
                    created_at=now,
                )
            )
            await session.commit()
        return {
            "request_id": request_id,
            "original_resume_id": original_resume_id,
            "tailored_resume_id": tailored_resume_id,
            "job_id": job_id,
            "improvements": improvements,
            "created_at": now,
        }

    async def get_improvement_by_tailored_resume(
        self, tailored_resume_id: str
    ) -> dict[str, Any] | None:
        """Get improvement record by tailored resume ID."""
        async with self._session() as session:
            result = await session.execute(
                select(Improvement).where(
                    Improvement.tailored_resume_id == tailored_resume_id
                )
            )
            row = result.scalars().first()
            return self._improvement_to_dict(row) if row else None

    # -- Application (tracker) operations -----------------------------------

    async def _next_position(self, session: AsyncSession, status: str) -> int:
        result = await session.execute(
            select(func.count())
            .select_from(Application)
            .where(Application.status == status)
        )
        return int(result.scalar() or 0)

    async def _renumber(self, session: AsyncSession, status: str) -> None:
        """Renumber a column's positions to a contiguous 0..n-1 sequence."""
        result = await session.execute(
            select(Application)
            .where(Application.status == status)
            .order_by(Application.position, Application.created_at)
        )
        for index, row in enumerate(result.scalars().all()):
            if row.position != index:
                row.position = index

    async def create_application(
        self,
        job_id: str,
        resume_id: str,
        master_resume_id: str | None = None,
        status: str = "applied",
        company: str | None = None,
        role: str | None = None,
        applied_at: str | None = None,
        notes: str | None = None,
        rejection_reason: str | None = None,
        interview_rounds: int | None = None,
    ) -> dict[str, Any]:
        """Create a tracker card, deduped on (job_id, resume_id).

        If a card for the same job+resume already exists it is returned as-is
        (survives double-submit / retried confirms).
        """
        async with self._session() as session:
            existing = await session.execute(
                select(Application).where(
                    Application.job_id == job_id, Application.resume_id == resume_id
                )
            )
            found = existing.scalars().first()
            if found is not None:
                return self._application_to_dict(found)

            now = _now()
            if applied_at is None and status != "saved":
                applied_at = now
            position = await self._next_position(session, status)
            row = Application(
                application_id=str(uuid4()),
                job_id=job_id,
                resume_id=resume_id,
                master_resume_id=master_resume_id,
                status=status,
                company=company,
                role=role,
                applied_at=applied_at,
                notes=notes,
                rejection_reason=rejection_reason,
                interview_rounds=interview_rounds,
                position=position,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                # A concurrent create won the (job_id, resume_id) unique
                # constraint — return the existing card instead of duplicating.
                await session.rollback()
                dup = await session.execute(
                    select(Application).where(
                        Application.job_id == job_id,
                        Application.resume_id == resume_id,
                    )
                )
                found = dup.scalars().first()
                if found is not None:
                    logger.debug(
                        "Deduped concurrent application create for job=%s resume=%s",
                        job_id,
                        resume_id,
                    )
                    return self._application_to_dict(found)
                raise
            return self._application_to_dict(row)

    async def list_applications(self, status: str | None = None) -> list[dict[str, Any]]:
        """List applications ordered by (status, position)."""
        async with self._session() as session:
            stmt = select(Application)
            if status is not None:
                stmt = stmt.where(Application.status == status)
            stmt = stmt.order_by(Application.status, Application.position)
            result = await session.execute(stmt)
            return [self._application_to_dict(row) for row in result.scalars().all()]

    async def get_application(self, application_id: str) -> dict[str, Any] | None:
        """Get an application by ID."""
        async with self._session() as session:
            row = await session.get(Application, application_id)
            return self._application_to_dict(row) if row else None

    async def update_application(
        self, application_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update an application; renumber columns when status/position change.

        ``position`` is interpreted as the desired index within the (possibly
        new) ``status`` column; siblings are renumbered server-side so the
        column stays a contiguous 0..n-1 sequence.
        """
        async with self._session() as session:
            row = await session.get(Application, application_id)
            if row is None:
                return None

            old_status = row.status
            new_status = updates.get("status", old_status)
            target_position = updates.get("position", None)

            for key in ("company", "role", "applied_at", "notes", "rejection_reason", "interview_rounds"):
                if key in updates:
                    setattr(row, key, updates[key])

            moved = "status" in updates or "position" in updates
            if moved:
                row.status = new_status
                # Park it out of the way, renumber both columns, then reinsert.
                row.position = 10_000_000
                await session.flush()
                if old_status != new_status:
                    await self._renumber(session, old_status)
                # Renumber the target column excluding this row, then splice in.
                siblings = await session.execute(
                    select(Application)
                    .where(
                        Application.status == new_status,
                        Application.application_id != application_id,
                    )
                    .order_by(Application.position, Application.created_at)
                )
                ordered = list(siblings.scalars().all())
                if target_position is None or target_position > len(ordered):
                    target_position = len(ordered)
                if target_position < 0:
                    target_position = 0
                ordered.insert(target_position, row)
                for index, item in enumerate(ordered):
                    item.position = index

            row.updated_at = _now()
            await session.commit()
            return self._application_to_dict(row)

    async def bulk_update_applications(
        self, application_ids: list[str], status: str
    ) -> int:
        """Move many applications to the end of ``status``. Returns count moved."""
        moved = 0
        async with self._session() as session:
            affected_old: set[str] = set()
            for application_id in application_ids:
                row = await session.get(Application, application_id)
                if row is None:
                    continue
                affected_old.add(row.status)
                row.status = status
                row.position = 20_000_000 + moved  # provisional, renumbered below
                row.updated_at = _now()
                moved += 1
            await session.flush()
            for old_status in affected_old - {status}:
                await self._renumber(session, old_status)
            await self._renumber(session, status)
            await session.commit()
        return moved

    async def delete_application(self, application_id: str) -> bool:
        """Delete an application; renumber its column."""
        async with self._session() as session:
            row = await session.get(Application, application_id)
            if row is None:
                return False
            status = row.status
            await session.delete(row)
            await session.flush()
            await self._renumber(session, status)
            await session.commit()
            return True

    async def bulk_delete_applications(self, application_ids: list[str]) -> int:
        """Delete many applications; renumber affected columns. Returns count."""
        deleted = 0
        async with self._session() as session:
            affected: set[str] = set()
            for application_id in application_ids:
                row = await session.get(Application, application_id)
                if row is None:
                    continue
                affected.add(row.status)
                await session.delete(row)
                deleted += 1
            await session.flush()
            for status in affected:
                await self._renumber(session, status)
            await session.commit()
        return deleted

    # -- Company (tracker) operations ---------------------------------------

    async def create_company(
        self,
        name: str,
        email: str | None = None,
        phone: str | None = None,
        address: str | None = None,
        city: str | None = None,
        country: str | None = None,
        website: str | None = None,
        company_size: str | None = None,
        company_type: str | None = None,
        linkedin_url: str | None = None,
        industry: str | None = None,
        status: str | None = None,
        year_founded: int | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Create a company, deduped on name (case-insensitive).

        If a company with the same lowercased name already exists it is
        returned as-is (survives double-submit); the caller decides whether to
        treat that as a conflict or a no-op.
        """
        async with self._session() as session:
            existing = await session.execute(
                select(Company).where(func.lower(Company.name) == name.lower())
            )
            found = existing.scalars().first()
            if found is not None:
                return self._company_to_dict(found)

            now = _now()
            row = Company(
                company_id=str(uuid4()),
                name=name,
                email=email,
                phone=phone,
                address=address,
                city=city,
                country=country,
                website=website,
                company_size=company_size,
                company_type=company_type,
                linkedin_url=linkedin_url,
                industry=industry,
                status=status,
                year_founded=year_founded,
                description=description,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                # A concurrent create won the name unique constraint — return
                # the existing row instead of duplicating.
                await session.rollback()
                dup = await session.execute(
                    select(Company).where(func.lower(Company.name) == name.lower())
                )
                found = dup.scalars().first()
                if found is not None:
                    logger.debug("Deduped concurrent company create for name=%s", name)
                    return self._company_to_dict(found)
                raise
            return self._company_to_dict(row)

    async def list_companies(self) -> list[dict[str, Any]]:
        """List all companies ordered by name (case-insensitive)."""
        async with self._session() as session:
            stmt = select(Company).order_by(func.lower(Company.name), Company.created_at)
            result = await session.execute(stmt)
            return [self._company_to_dict(row) for row in result.scalars().all()]

    async def get_company(self, company_id: str) -> dict[str, Any] | None:
        """Get a company by ID."""
        async with self._session() as session:
            row = await session.get(Company, company_id)
            return self._company_to_dict(row) if row else None

    async def get_company_by_name(self, name: str) -> dict[str, Any] | None:
        """Get a company by name (case-insensitive)."""
        async with self._session() as session:
            result = await session.execute(
                select(Company).where(func.lower(Company.name) == name.lower())
            )
            row = result.scalars().first()
            return self._company_to_dict(row) if row else None

    async def update_company(
        self, company_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update a company's editable fields. Returns None when not found."""
        async with self._session() as session:
            row = await session.get(Company, company_id)
            if row is None:
                return None

            new_name = updates.get("name")
            if new_name is not None and new_name.lower() != row.name.lower():
                conflict = await session.execute(
                    select(Company).where(
                        func.lower(Company.name) == new_name.lower(),
                        Company.company_id != company_id,
                    )
                )
                if conflict.scalars().first() is not None:
                    raise ValueError(f"Company with name {new_name!r} already exists")

            for key in (
                "name",
                "email",
                "phone",
                "address",
                "city",
                "country",
                "website",
                "company_size",
                "company_type",
                "linkedin_url",
                "industry",
                "status",
                "year_founded",
                "description",
            ):
                if key in updates:
                    setattr(row, key, updates[key])

            row.updated_at = _now()
            try:
                await session.commit()
            except IntegrityError:
                # Renaming to a name that already exists — surface as a
                # conflict to the caller.
                await session.rollback()
                raise ValueError(f"Company with name {updates.get('name')!r} already exists")
            return self._company_to_dict(row)

    async def delete_company(self, company_id: str) -> bool:
        """Delete a company. Returns False when not found."""
        async with self._session() as session:
            row = await session.get(Company, company_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def bulk_delete_companies(self, company_ids: list[str]) -> int:
        """Delete many companies (missing ids are skipped). Returns count."""
        deleted = 0
        async with self._session() as session:
            for company_id in company_ids:
                row = await session.get(Company, company_id)
                if row is None:
                    continue
                await session.delete(row)
                deleted += 1
            await session.commit()
        return deleted

    # -- Contact (tracker) operations --------------------------------------

    async def create_contact(
        self,
        name: str,
        email: str | None = None,
        company: str | None = None,
        location: str | None = None,
        goal: str | None = None,
        status: str | None = None,
        relationship: str | None = None,
        follow_up_date: str | None = None,
        description: str | None = None,
        linkedin_url: str | None = None,
        website_url: str | None = None,
    ) -> dict[str, Any]:
        """Create a contact, deduped on name (case-insensitive).

        If a contact with the same lowercased name already exists it is
        returned as-is (survives double-submit); the caller decides whether to
        treat that as a conflict or a no-op.
        """
        async with self._session() as session:
            existing = await session.execute(
                select(Contact).where(func.lower(Contact.name) == name.lower())
            )
            found = existing.scalars().first()
            if found is not None:
                return self._contact_to_dict(found)

            now = _now()
            row = Contact(
                contact_id=str(uuid4()),
                name=name,
                email=email,
                company=company,
                location=location,
                goal=goal,
                status=status,
                relationship=relationship,
                follow_up_date=follow_up_date,
                description=description,
                linkedin_url=linkedin_url,
                website_url=website_url,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                # A concurrent create won the name unique constraint — return
                # the existing row instead of duplicating.
                await session.rollback()
                dup = await session.execute(
                    select(Contact).where(func.lower(Contact.name) == name.lower())
                )
                found = dup.scalars().first()
                if found is not None:
                    logger.debug("Deduped concurrent contact create for name=%s", name)
                    return self._contact_to_dict(found)
                raise
            return self._contact_to_dict(row)

    async def list_contacts(self) -> list[dict[str, Any]]:
        """List all contacts ordered by name (case-insensitive)."""
        async with self._session() as session:
            stmt = select(Contact).order_by(func.lower(Contact.name), Contact.created_at)
            result = await session.execute(stmt)
            return [self._contact_to_dict(row) for row in result.scalars().all()]

    async def get_contact(self, contact_id: str) -> dict[str, Any] | None:
        """Get a contact by ID."""
        async with self._session() as session:
            row = await session.get(Contact, contact_id)
            return self._contact_to_dict(row) if row else None

    async def get_contact_by_name(self, name: str) -> dict[str, Any] | None:
        """Get a contact by name (case-insensitive)."""
        async with self._session() as session:
            result = await session.execute(
                select(Contact).where(func.lower(Contact.name) == name.lower())
            )
            row = result.scalars().first()
            return self._contact_to_dict(row) if row else None

    async def update_contact(
        self, contact_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update a contact's editable fields. Returns None when not found."""
        async with self._session() as session:
            row = await session.get(Contact, contact_id)
            if row is None:
                return None

            new_name = updates.get("name")
            if new_name is not None and new_name.lower() != row.name.lower():
                conflict = await session.execute(
                    select(Contact).where(
                        func.lower(Contact.name) == new_name.lower(),
                        Contact.contact_id != contact_id,
                    )
                )
                if conflict.scalars().first() is not None:
                    raise ValueError(f"Contact with name {new_name!r} already exists")

            for key in (
                "name",
                "email",
                "company",
                "location",
                "goal",
                "status",
                "relationship",
                "follow_up_date",
                "description",
                "linkedin_url",
                "website_url",
            ):
                if key in updates:
                    setattr(row, key, updates[key])

            row.updated_at = _now()
            try:
                await session.commit()
            except IntegrityError:
                # Renaming to a name that already exists — surface as a
                # conflict to the caller.
                await session.rollback()
                raise ValueError(f"Contact with name {updates.get('name')!r} already exists")
            return self._contact_to_dict(row)

    async def delete_contact(self, contact_id: str) -> bool:
        """Delete a contact. Returns False when not found."""
        async with self._session() as session:
            row = await session.get(Contact, contact_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def bulk_delete_contacts(self, contact_ids: list[str]) -> int:
        """Delete many contacts (missing ids are skipped). Returns count."""
        deleted = 0
        async with self._session() as session:
            for contact_id in contact_ids:
                row = await session.get(Contact, contact_id)
                if row is None:
                    continue
                await session.delete(row)
                deleted += 1
            await session.commit()
        return deleted

    # -- Sent email history --------------------------------------------------

    async def create_sent_email(
        self,
        company_id: str | None,
        company_name: str,
        recipient_email: str,
        subject: str,
        body: str,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Persist a historical record of a sent outreach email."""
        log_id = str(uuid4())
        now = _now()
        async with self._session() as session:
            session.add(
                SentEmail(
                    log_id=log_id,
                    company_id=company_id,
                    company_name=company_name,
                    recipient_email=recipient_email,
                    subject=subject,
                    body=body,
                    attachments_json=json.dumps(attachments or [], ensure_ascii=False),
                    sent_at=now,
                )
            )
            await session.commit()
        return {
            "log_id": log_id,
            "company_id": company_id,
            "company_name": company_name,
            "recipient_email": recipient_email,
            "subject": subject,
            "body": body,
            "attachments": attachments or [],
            "sent_at": now,
        }

    async def list_sent_emails(
        self, company_id: str | None = None
    ) -> list[dict[str, Any]]:
        """List sent emails, newest first, optionally filtered by company."""
        async with self._session() as session:
            stmt = select(SentEmail).order_by(SentEmail.sent_at.desc())
            if company_id:
                stmt = stmt.where(SentEmail.company_id == company_id)
            result = await session.execute(stmt)
            return [self._sent_email_to_dict(row) for row in result.scalars().all()]

    def _email_account_to_dict(self, row: EmailAccount, include_secrets: bool = False) -> dict[str, Any]:
        data = {
            "account_id": row.account_id,
            "user_id": row.user_id,
            "provider": row.provider,
            "email": row.email,
            "display_name": row.display_name,
            "is_default": row.is_default,
            "smtp_host": row.smtp_host,
            "smtp_port": row.smtp_port,
            "use_tls": row.use_tls,
            "has_password": bool(row.encrypted_password),
            "has_oauth": bool(row.encrypted_access_token or row.encrypted_refresh_token),
            "email_signature": row.email_signature,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }
        if include_secrets:
            data["encrypted_password"] = row.encrypted_password
            data["encrypted_access_token"] = row.encrypted_access_token
            data["encrypted_refresh_token"] = row.encrypted_refresh_token
            data["encrypted_client_secret"] = row.encrypted_client_secret
            data["token_expiry"] = row.token_expiry
            data["oauth_client_id"] = row.oauth_client_id
        return data

    async def list_email_accounts(self) -> list[dict[str, Any]]:
        async with self._session() as session:
            stmt = select(EmailAccount).order_by(EmailAccount.is_default.desc(), EmailAccount.created_at.asc())
            result = await session.execute(stmt)
            return [self._email_account_to_dict(row) for row in result.scalars().all()]

    async def get_email_account(self, account_id: str, include_secrets: bool = False) -> dict[str, Any] | None:
        async with self._session() as session:
            stmt = select(EmailAccount).where(EmailAccount.account_id == account_id)
            result = await session.execute(stmt)
            row = result.scalar_one_or_none()
            return self._email_account_to_dict(row, include_secrets=include_secrets) if row else None

    async def get_default_email_account(self, include_secrets: bool = False) -> dict[str, Any] | None:
        async with self._session() as session:
            stmt = select(EmailAccount).where(EmailAccount.is_default.is_(True)).limit(1)
            result = await session.execute(stmt)
            row = result.scalar_one_or_none()
            if not row:
                stmt_first = select(EmailAccount).order_by(EmailAccount.created_at.asc()).limit(1)
                result_first = await session.execute(stmt_first)
                row = result_first.scalar_one_or_none()
            return self._email_account_to_dict(row, include_secrets=include_secrets) if row else None

    async def create_email_account(self, data: dict[str, Any]) -> dict[str, Any]:
        account_id = data.get("account_id") or str(uuid4())
        now = _now()
        async with self._session() as session:
            if data.get("is_default"):
                await session.execute(
                    update(EmailAccount).values(is_default=False)
                )
            row = EmailAccount(
                account_id=account_id,
                provider=data.get("provider", "smtp"),
                email=data.get("email", ""),
                display_name=data.get("display_name", ""),
                is_default=bool(data.get("is_default", False)),
                smtp_host=data.get("smtp_host"),
                smtp_port=int(data.get("smtp_port", 587)),
                use_tls=bool(data.get("use_tls", True)),
                encrypted_password=data.get("encrypted_password"),
                encrypted_access_token=data.get("encrypted_access_token"),
                encrypted_refresh_token=data.get("encrypted_refresh_token"),
                token_expiry=data.get("token_expiry"),
                oauth_client_id=data.get("oauth_client_id"),
                encrypted_client_secret=data.get("encrypted_client_secret"),
                email_signature=data.get("email_signature"),
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return self._email_account_to_dict(row)

    async def update_email_account(self, account_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        async with self._session() as session:
            if data.get("is_default"):
                await session.execute(
                    update(EmailAccount).where(EmailAccount.account_id != account_id).values(is_default=False)
                )
            stmt = select(EmailAccount).where(EmailAccount.account_id == account_id)
            result = await session.execute(stmt)
            row = result.scalar_one_or_none()
            if not row:
                return None
            for key, val in data.items():
                if hasattr(row, key) and key != "account_id":
                    setattr(row, key, val)
            row.updated_at = _now()
            await session.commit()
            return self._email_account_to_dict(row)

    async def delete_email_account(self, account_id: str) -> bool:
        async with self._session() as session:
            stmt = delete(EmailAccount).where(EmailAccount.account_id == account_id)
            result = await session.execute(stmt)
            await session.commit()
            return result.rowcount > 0

    async def set_default_email_account(self, account_id: str) -> dict[str, Any] | None:
        async with self._session() as session:
            await session.execute(update(EmailAccount).values(is_default=False))
            stmt = update(EmailAccount).where(EmailAccount.account_id == account_id).values(is_default=True)
            result = await session.execute(stmt)
            await session.commit()
            if result.rowcount == 0:
                return None
            return await self.get_email_account(account_id)

    # -- Practice session history ---------------------------------------------

    async def create_practice_session(
        self,
        scenario_id: str | None,
        scenario_title: str,
        scenario_description: str | None,
        duration_minutes: int | None,
        answer: str,
        score: int | None,
        level: str | None,
        feedback: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist a recorded interview-practice session with its feedback."""
        session_id = str(uuid4())
        now = _now()
        async with self._session() as session:
            session.add(
                PracticeSession(
                    session_id=session_id,
                    scenario_id=scenario_id,
                    scenario_title=scenario_title,
                    scenario_description=scenario_description,
                    duration_minutes=duration_minutes,
                    answer=answer,
                    score=score,
                    level=level,
                    feedback_json=json.dumps(feedback or {}, ensure_ascii=False),
                    created_at=now,
                )
            )
            await session.commit()
        return {
            "session_id": session_id,
            "scenario_id": scenario_id,
            "scenario_title": scenario_title,
            "scenario_description": scenario_description,
            "duration_minutes": duration_minutes,
            "answer": answer,
            "score": score,
            "level": level,
            "feedback": feedback or {},
            "created_at": now,
        }

    async def list_practice_sessions(
        self, limit: int = 50
    ) -> list[dict[str, Any]]:
        """List practice sessions, newest first."""
        limit = max(1, min(int(limit), 200))
        async with self._session() as session:
            stmt = select(PracticeSession).order_by(
                PracticeSession.created_at.desc()
            ).limit(limit)
            result = await session.execute(stmt)
            return [self._practice_session_to_dict(row) for row in result.scalars().all()]

    # -- Chat thread/message/memory operations -------------------------------

    @staticmethod
    def _pending_action_to_dict(row: PendingAction) -> dict[str, Any]:
        import json as _json
        try:
            args = _json.loads(row.args_json) if row.args_json else {}
        except (ValueError, TypeError):
            args = {}
        return {
            "token": row.token,
            "thread_id": row.thread_id,
            "tool": row.tool,
            "args": args,
            "summary": row.summary,
            "status": row.status,
            "created_at": row.created_at,
            "expires_at": row.expires_at,
        }

    async def add_pending_action(self, thread_id: str, tool: str, args: dict[str, Any], summary: str, expires_in_minutes: int = 60) -> str:
        """Store a pending tool action in the database and return a secure token."""
        from app.models import PendingAction
        import json as _json
        import uuid
        from datetime import datetime, timedelta, timezone

        token = uuid.uuid4().hex
        expires_at = (datetime.now(timezone.utc) + timedelta(minutes=expires_in_minutes)).isoformat()
        now = _now()

        async with self._session() as session:
            row = PendingAction(
                token=token,
                thread_id=thread_id,
                tool=tool,
                args_json=_json.dumps(args),
                summary=summary,
                status="pending",
                created_at=now,
                expires_at=expires_at
            )
            session.add(row)
            await session.commit()
            return token

    async def get_pending_action(self, token: str, thread_id: str) -> dict[str, Any] | None:
        """Retrieve a pending action by token, ensuring it belongs to the given thread and is not expired."""
        from app.models import PendingAction
        from datetime import datetime, timedelta, timezone

        async with self._session() as session:
            result = await session.execute(
                select(PendingAction).where(
                    PendingAction.token == token,
                    PendingAction.thread_id == thread_id,
                    PendingAction.status == "pending"
                )
            )
            row = result.scalars().first()
            if not row:
                return None
            
            expires_at = datetime.fromisoformat(row.expires_at)
            if datetime.now(timezone.utc) > expires_at:
                return None
                
            return self._pending_action_to_dict(row)

    async def delete_pending_action(self, token: str, thread_id: str) -> bool:
        """Delete a pending action by token and thread_id."""
        from app.models import PendingAction

        async with self._session() as session:
            result = await session.execute(
                select(PendingAction).where(
                    PendingAction.token == token,
                    PendingAction.thread_id == thread_id
                )
            )
            row = result.scalars().first()
            if row:
                await session.delete(row)
                await session.commit()
                return True
            return False

    async def update_pending_action_status(self, token: str, thread_id: str, status: str) -> bool:
        """Update the status of a pending action."""
        from app.models import PendingAction

        async with self._session() as session:
            result = await session.execute(
                select(PendingAction).where(
                    PendingAction.token == token,
                    PendingAction.thread_id == thread_id
                )
            )
            row = result.scalars().first()
            if row:
                row.status = status
                await session.commit()
                return True
            return False

    @staticmethod
    def _chat_thread_to_dict(row: ChatThread) -> dict[str, Any]:
        import json as _json
        skills_raw = getattr(row, "skills", "[]")
        try:
            skills = _json.loads(skills_raw) if skills_raw else []
        except (ValueError, TypeError):
            skills = []
        return {
            "thread_id": row.thread_id,
            "title": row.title,
            "mode": row.mode,
            "skills": skills,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _chat_message_to_dict(row: ChatMessage) -> dict[str, Any]:
        result: dict[str, Any] = {
            "message_id": row.message_id,
            "thread_id": row.thread_id,
            "role": row.role,
            "content": row.content,
            "created_at": row.created_at,
            "parent_message_id": row.parent_message_id,
            "version": row.version,
            "superseded": row.superseded,
        }
        if row.envelope_json:
            try:
                result["envelope"] = json.loads(row.envelope_json)
            except (json.JSONDecodeError, TypeError):
                result["envelope"] = None
        else:
            result["envelope"] = None
        if row.stream_events_json:
            try:
                result["stream_events"] = json.loads(row.stream_events_json)
            except (json.JSONDecodeError, TypeError):
                result["stream_events"] = None
        else:
            result["stream_events"] = None
        return result

    @staticmethod
    def _chat_memory_to_dict(row: ChatMemory) -> dict[str, Any]:
        return {
            "memory_id": row.memory_id,
            "user_id": row.user_id,
            "statement": row.statement,
            "source_thread_id": row.source_thread_id,
            "active": row.active,
            "created_at": row.created_at,
        }

    async def create_chat_thread(
        self, title: str = "New Chat", mode: str = "ask", skills: list[str] | None = None
    ) -> dict[str, Any]:
        """Create a new chat thread."""
        import json as _json
        thread_id = str(uuid4())
        now = _now()
        skills_json = _json.dumps(skills or [])
        async with self._session() as session:
            session.add(
                ChatThread(
                    thread_id=thread_id,
                    title=title,
                    mode=mode,
                    skills=skills_json,
                    created_at=now,
                    updated_at=now,
                )
            )
            await session.commit()
        return {"thread_id": thread_id, "title": title, "mode": mode, "skills": skills or [], "created_at": now, "updated_at": now}

    async def list_chat_threads(self) -> list[dict[str, Any]]:
        """List chat threads with message counts, newest first."""
        async with self._session() as session:
            # Get threads
            stmt = select(ChatThread).order_by(ChatThread.updated_at.desc())
            result = await session.execute(stmt)
            threads = [self._chat_thread_to_dict(row) for row in result.scalars().all()]
            # Attach last message preview + count per thread
            for thread in threads:
                tid = thread["thread_id"]
                count_stmt = (
                    select(func.count())
                    .select_from(ChatMessage)
                    .where(ChatMessage.thread_id == tid)
                )
                count_result = await session.execute(count_stmt)
                thread["message_count"] = count_result.scalar() or 0
                # Last message preview
                preview_stmt = (
                    select(ChatMessage)
                    .where(ChatMessage.thread_id == tid)
                    .order_by(ChatMessage.created_at.desc())
                    .limit(1)
                )
                preview_result = await session.execute(preview_stmt)
                last_msg = preview_result.scalars().first()
                thread["last_preview"] = (last_msg.content[:80] if last_msg else "")
            return threads

    async def get_chat_thread(self, thread_id: str) -> dict[str, Any] | None:
        """Get a single chat thread."""
        async with self._session() as session:
            result = await session.execute(
                select(ChatThread).where(ChatThread.thread_id == thread_id)
            )
            row = result.scalars().first()
            return self._chat_thread_to_dict(row) if row else None

    async def update_chat_thread(
        self, thread_id: str, title: str | None = None, mode: str | None = None,
        skills: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Update thread title, mode, and/or skills. Returns the updated thread."""
        import json as _json
        now = _now()
        async with self._session() as session:
            result = await session.execute(
                select(ChatThread).where(ChatThread.thread_id == thread_id)
            )
            row = result.scalars().first()
            if row is None:
                return None
            if title is not None:
                row.title = title
            if mode is not None:
                row.mode = mode
            if skills is not None:
                row.skills = _json.dumps(skills)
            row.updated_at = now
            await session.commit()
            return self._chat_thread_to_dict(row)

    async def delete_chat_thread(self, thread_id: str) -> bool:
        """Delete a thread and all its messages. Returns True if deleted."""
        async with self._session() as session:
            # Delete messages first
            await session.execute(
                delete(ChatMessage).where(ChatMessage.thread_id == thread_id)
            )
            result = await session.execute(
                delete(ChatThread).where(ChatThread.thread_id == thread_id)
            )
            await session.commit()
            return result.rowcount > 0

    async def list_chat_messages(
        self, thread_id: str, limit: int = 50, include_superseded: bool = False,
    ) -> list[dict[str, Any]]:
        """List messages in a thread, oldest first."""
        limit = max(1, min(int(limit), 100))
        async with self._session() as session:
            stmt = (
                select(ChatMessage)
                .where(ChatMessage.thread_id == thread_id)
                .order_by(ChatMessage.created_at.asc())
                .limit(limit)
            )
            if not include_superseded:
                stmt = stmt.where(ChatMessage.superseded == False)  # noqa: E712
            result = await session.execute(stmt)
            return [self._chat_message_to_dict(row) for row in result.scalars().all()]

    async def add_chat_message(
        self,
        thread_id: str,
        role: str,
        content: str,
        envelope: dict[str, Any] | None = None,
        parent_message_id: str | None = None,
        version: int = 1,
        stream_events: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Persist a single chat message."""
        message_id = str(uuid4())
        now = _now()
        async with self._session() as session:
            session.add(
                ChatMessage(
                    message_id=message_id,
                    thread_id=thread_id,
                    role=role,
                    content=content,
                    envelope_json=json.dumps(envelope, ensure_ascii=False) if envelope else None,
                    created_at=now,
                    parent_message_id=parent_message_id,
                    version=version,
                    stream_events_json=json.dumps(stream_events, ensure_ascii=False) if stream_events else None,
                )
            )
            # Also bump thread.updated_at
            thread_result = await session.execute(
                select(ChatThread).where(ChatThread.thread_id == thread_id)
            )
            thread_row = thread_result.scalars().first()
            if thread_row is not None:
                thread_row.updated_at = now
            await session.commit()
        return {
            "message_id": message_id,
            "thread_id": thread_id,
            "role": role,
            "content": content,
            "envelope": envelope,
            "created_at": now,
            "parent_message_id": parent_message_id,
            "version": version,
        }

    async def supersede_messages(self, message_ids: list[str]) -> None:
        """Mark messages as superseded (hidden from normal view)."""
        if not message_ids:
            return
        async with self._session() as session:
            stmt = (
                update(ChatMessage)
                .where(ChatMessage.message_id.in_(message_ids))
                .values(superseded=True)
            )
            await session.execute(stmt)
            await session.commit()

    async def update_chat_message_stream_events(self, message_id: str, events: list) -> None:
        """Update stream_events_json for a message."""
        async with self._session() as session:
            stmt = (
                update(ChatMessage)
                .where(ChatMessage.message_id == message_id)
                .values(stream_events_json=json.dumps(events, ensure_ascii=False))
            )
            await session.execute(stmt)
            await session.commit()

    async def supersede_from(self, thread_id: str, from_message_id: str) -> int:
        """Supersede a message and all messages after it in a thread. Returns count."""
        async with self._session() as session:
            # Find the message and its position
            ref = await session.execute(
                select(ChatMessage).where(ChatMessage.message_id == from_message_id)
            )
            ref_row = ref.scalars().first()
            if not ref_row:
                return 0
            # Supersede this message and all messages after it in the thread
            stmt = (
                update(ChatMessage)
                .where(
                    ChatMessage.thread_id == thread_id,
                    ChatMessage.created_at >= ref_row.created_at,
                    ChatMessage.superseded == False,  # noqa: E712
                )
                .values(superseded=True)
            )
            result = await session.execute(stmt)
            await session.commit()
            return result.rowcount or 0

    async def get_message_versions(self, thread_id: str, message_id: str) -> list[dict[str, Any]]:
        """Get all versions of a message by following parent_message_id chain."""
        async with self._session() as session:
            # Find the message
            msg_result = await session.execute(
                select(ChatMessage).where(ChatMessage.message_id == message_id)
            )
            msg_row = msg_result.scalars().first()
            if not msg_row:
                return []

            # Walk up the parent chain to find the root
            root_id = message_id
            current = msg_row
            while current.parent_message_id:
                parent_result = await session.execute(
                    select(ChatMessage).where(ChatMessage.message_id == current.parent_message_id)
                )
                parent = parent_result.scalars().first()
                if not parent:
                    break
                root_id = parent.message_id
                current = parent

            # Now walk down from root to collect all versions
            versions = []
            current_id: str | None = root_id
            while current_id:
                v_result = await session.execute(
                    select(ChatMessage).where(
                        ChatMessage.message_id == current_id,
                        ChatMessage.thread_id == thread_id,
                    )
                )
                v_row = v_result.scalars().first()
                if not v_row:
                    break
                versions.append(self._chat_message_to_dict(v_row))
                # Find child
                child_result = await session.execute(
                    select(ChatMessage).where(
                        ChatMessage.parent_message_id == current_id,
                        ChatMessage.thread_id == thread_id,
                    )
                )
                child = child_result.scalars().first()
                current_id = child.message_id if child else None

            return versions

    # -- Chat evaluation operations -------------------------------------------

    async def save_chat_evaluation(
        self,
        eval_id: str,
        thread_id: str,
        input_text: str,
        output_text: str,
        context: str,
        message_id: str | None = None,
        relevancy_score: float | None = None,
        faithfulness_score: float | None = None,
        hallucination_score: float | None = None,
        bias_score: float | None = None,
        coherence_score: float | None = None,
        overall_score: float | None = None,
        metadata_json: str | None = None,
    ) -> None:
        """Save a chat evaluation result to the database."""
        from app.models import ChatEvaluation

        async with self._session() as session:
            row = ChatEvaluation(
                id=eval_id,
                thread_id=thread_id,
                message_id=message_id,
                input_text=input_text,
                output_text=output_text,
                context=context,
                relevancy_score=relevancy_score,
                faithfulness_score=faithfulness_score,
                hallucination_score=hallucination_score,
                bias_score=bias_score,
                coherence_score=coherence_score,
                overall_score=overall_score,
                metadata_json=metadata_json,
            )
            session.add(row)
            await session.commit()

    async def list_chat_evaluations(
        self, thread_id: str | None = None, limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List recent chat evaluations, newest first."""
        from app.models import ChatEvaluation

        limit = max(1, min(int(limit), 200))
        async with self._session() as session:
            stmt = select(ChatEvaluation).order_by(ChatEvaluation.created_at.desc())
            if thread_id:
                stmt = stmt.where(ChatEvaluation.thread_id == thread_id)
            stmt = stmt.limit(limit)
            result = await session.execute(stmt)
            return [
                {
                    "id": r.id,
                    "thread_id": r.thread_id,
                    "message_id": r.message_id,
                    "input_text": r.input_text,
                    "output_text": r.output_text,
                    "relevancy_score": r.relevancy_score,
                    "faithfulness_score": r.faithfulness_score,
                    "hallucination_score": r.hallucination_score,
                    "bias_score": r.bias_score,
                    "coherence_score": r.coherence_score,
                    "overall_score": r.overall_score,
                    "created_at": r.created_at,
                }
                for r in result.scalars().all()
            ]

    async def get_chat_evaluation_stats(self) -> dict[str, Any]:
        """Get aggregate evaluation stats."""
        from app.models import ChatEvaluation
        from sqlalchemy import func

        async with self._session() as session:
            result = await session.execute(
                select(
                    func.count(),
                    func.avg(ChatEvaluation.relevancy_score),
                    func.avg(ChatEvaluation.faithfulness_score),
                    func.avg(ChatEvaluation.hallucination_score),
                    func.avg(ChatEvaluation.bias_score),
                    func.avg(ChatEvaluation.coherence_score),
                    func.avg(ChatEvaluation.overall_score),
                )
            )
            row = result.one()
            return {
                "total_evaluations": row[0],
                "avg_relevancy": round(float(row[1]), 3) if row[1] else None,
                "avg_faithfulness": round(float(row[2]), 3) if row[2] else None,
                "avg_hallucination": round(float(row[3]), 3) if row[3] else None,
                "avg_bias": round(float(row[4]), 3) if row[4] else None,
                "avg_coherence": round(float(row[5]), 3) if row[5] else None,
                "avg_overall": round(float(row[6]), 3) if row[6] else None,
            }

    # -- Chat memory operations ----------------------------------------------

    async def list_active_chat_memories(self, limit: int = 20) -> list[dict[str, Any]]:
        """List active memories, newest first."""
        limit = max(1, min(int(limit), 50))
        async with self._session() as session:
            stmt = (
                select(ChatMemory)
                .where(ChatMemory.active == True)  # noqa: E712
                .order_by(ChatMemory.created_at.desc())
                .limit(limit)
            )
            result = await session.execute(stmt)
            return [self._chat_memory_to_dict(row) for row in result.scalars().all()]

    async def create_chat_memory(
        self, statement: str, source_thread_id: str | None = None
    ) -> dict[str, Any] | None:
        """Save a memory statement. Returns None if already exists (dedup)."""
        memory_id = str(uuid4())
        now = _now()
        async with self._session() as session:
            # Check for existing (case-insensitive)
            existing = await session.execute(
                select(ChatMemory).where(
                    func.lower(ChatMemory.statement) == statement.strip().lower()
                )
            )
            if existing.scalars().first() is not None:
                return None
            session.add(
                ChatMemory(
                    memory_id=memory_id,
                    statement=statement.strip(),
                    source_thread_id=source_thread_id,
                    active=True,
                    created_at=now,
                )
            )
            await session.commit()
        return {
            "memory_id": memory_id,
            "statement": statement.strip(),
            "source_thread_id": source_thread_id,
            "active": True,
            "created_at": now,
        }

    async def dismiss_chat_memory(self, memory_id: str) -> bool:
        """Deactivate a memory. Returns True if found."""
        async with self._session() as session:
            result = await session.execute(
                select(ChatMemory).where(ChatMemory.memory_id == memory_id)
            )
            row = result.scalars().first()
            if row is None:
                return False
            row.active = False
            await session.commit()
            return True

    async def memory_statement_exists(self, statement: str) -> bool:
        """Check if a memory statement already exists (case-insensitive)."""
        async with self._session() as session:
            result = await session.execute(
                select(func.count())
                .select_from(ChatMemory)
                .where(func.lower(ChatMemory.statement) == statement.strip().lower())
            )
            return (result.scalar() or 0) > 0

    async def get_career_profile(self) -> dict[str, Any] | None:
        """Get the single career profile row, if any."""
        async with self._session() as session:
            result = await session.execute(select(CareerProfile))
            row = result.scalars().first()
            return self._career_profile_to_dict(row) if row else None

    async def create_career_profile(self) -> dict[str, Any]:
        """Create an empty career profile row (idempotent)."""
        async with self._session() as session:
            result = await session.execute(select(CareerProfile))
            existing = result.scalars().first()
            if existing is not None:
                return self._career_profile_to_dict(existing)
            now = _now()
            row = CareerProfile(
                profile_id=str(uuid4()),
                career_goals=[],
                target_roles=[],
                target_locations=[],
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return self._career_profile_to_dict(row)

    async def update_career_profile(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Update the career profile row (creating it first when absent)."""
        profile = await self.get_career_profile()
        if profile is None:
            profile = await self.create_career_profile()

        editable = (
            "name",
            "title",
            "email",
            "phone",
            "location",
            "website",
            "linkedin",
            "github",
            "summary",
            "career_goals",
            "target_roles",
            "target_locations",
            "target_salary_min",
            "target_salary_max",
            "work_experience",
            "languages",
            "awards",
            "source_resume_id",
            "source_resume_title",
            "avatar",
            "email_signature",
        )
        async with self._session() as session:
            row = await session.get(CareerProfile, profile["profile_id"])
            if row is None:
                raise ValueError(f"Career profile not found: {profile['profile_id']}")
            for key in editable:
                if key in updates:
                    setattr(row, key, updates[key])
            row.updated_at = _now()
            await session.commit()
            return self._career_profile_to_dict(row)

    # -- Career skills ------------------------------------------------------

    async def create_career_skill(
        self,
        name: str,
        category: str | None = None,
        proficiency: int | None = None,
        years_experience: int | None = None,
        last_used: str | None = None,
    ) -> dict[str, Any]:
        """Create a skill, deduped on name (case-insensitive).

        If a skill with the same lowercased name already exists it is returned
        as-is; the caller decides whether to treat that as a conflict or a
        no-op.
        """
        async with self._session() as session:
            existing = await session.execute(
                select(CareerSkill).where(func.lower(CareerSkill.name) == name.lower())
            )
            found = existing.scalars().first()
            if found is not None:
                return self._career_skill_to_dict(found)

            now = _now()
            row = CareerSkill(
                skill_id=str(uuid4()),
                name=name,
                category=category,
                proficiency=proficiency,
                years_experience=years_experience,
                last_used=last_used,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                dup = await session.execute(
                    select(CareerSkill).where(
                        func.lower(CareerSkill.name) == name.lower()
                    )
                )
                found = dup.scalars().first()
                if found is not None:
                    logger.debug("Deduped concurrent skill create for name=%s", name)
                    return self._career_skill_to_dict(found)
                raise
            return self._career_skill_to_dict(row)

    async def list_career_skills(self) -> list[dict[str, Any]]:
        """List all skills ordered by name (case-insensitive)."""
        async with self._session() as session:
            result = await session.execute(
                select(CareerSkill).order_by(func.lower(CareerSkill.name))
            )
            return [self._career_skill_to_dict(row) for row in result.scalars().all()]

    async def get_career_skill(self, skill_id: str) -> dict[str, Any] | None:
        """Get a skill by ID."""
        async with self._session() as session:
            row = await session.get(CareerSkill, skill_id)
            return self._career_skill_to_dict(row) if row else None

    async def get_career_skill_by_name(self, name: str) -> dict[str, Any] | None:
        """Get a skill by name (case-insensitive)."""
        async with self._session() as session:
            result = await session.execute(
                select(CareerSkill).where(func.lower(CareerSkill.name) == name.lower())
            )
            row = result.scalars().first()
            return self._career_skill_to_dict(row) if row else None

    async def update_career_skill(
        self, skill_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update a skill's editable fields. Returns None when not found.

        Raises ValueError when renaming onto an existing skill name.
        """
        async with self._session() as session:
            row = await session.get(CareerSkill, skill_id)
            if row is None:
                return None

            new_name = updates.get("name")
            if new_name is not None and new_name.lower() != row.name.lower():
                conflict = await session.execute(
                    select(CareerSkill).where(
                        func.lower(CareerSkill.name) == new_name.lower(),
                        CareerSkill.skill_id != skill_id,
                    )
                )
                if conflict.scalars().first() is not None:
                    raise ValueError(f"Skill with name {new_name!r} already exists")

            for key in ("name", "category", "proficiency", "years_experience", "last_used"):
                if key in updates:
                    setattr(row, key, updates[key])

            row.updated_at = _now()
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                raise ValueError(f"Skill with name {updates.get('name')!r} already exists")
            return self._career_skill_to_dict(row)

    async def delete_career_skill(self, skill_id: str) -> bool:
        """Delete a skill. Returns False when not found."""
        async with self._session() as session:
            row = await session.get(CareerSkill, skill_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    # -- Career certifications ----------------------------------------------

    async def create_career_certification(
        self,
        name: str,
        issuer: str | None = None,
        date_obtained: str | None = None,
        url: str | None = None,
    ) -> dict[str, Any]:
        """Create a certification entry."""
        now = _now()
        async with self._session() as session:
            row = CareerCertification(
                certification_id=str(uuid4()),
                name=name,
                issuer=issuer,
                date_obtained=date_obtained,
                url=url,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return self._career_certification_to_dict(row)

    async def list_career_certifications(self) -> list[dict[str, Any]]:
        """List all certifications ordered by name."""
        async with self._session() as session:
            result = await session.execute(
                select(CareerCertification).order_by(CareerCertification.name)
            )
            return [
                self._career_certification_to_dict(row) for row in result.scalars().all()
            ]

    async def update_career_certification(
        self, certification_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update a certification's editable fields. Returns None when not found."""
        async with self._session() as session:
            row = await session.get(CareerCertification, certification_id)
            if row is None:
                return None
            for key in ("name", "issuer", "date_obtained", "url"):
                if key in updates:
                    setattr(row, key, updates[key])
            row.updated_at = _now()
            await session.commit()
            return self._career_certification_to_dict(row)

    async def delete_career_certification(self, certification_id: str) -> bool:
        """Delete a certification. Returns False when not found."""
        async with self._session() as session:
            row = await session.get(CareerCertification, certification_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    # -- Career graph nodes (education / projects / achievements) -----------

    async def list_career_education(self) -> list[dict[str, Any]]:
        """List education entries in insertion order (chronology matters)."""
        async with self._session() as session:
            result = await session.execute(select(CareerEducation))
            return [self._career_education_to_dict(row) for row in result.scalars().all()]

    async def create_career_education(
        self,
        institution: str,
        degree: str | None = None,
        years: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        """Create an education entry."""
        now = _now()
        async with self._session() as session:
            row = CareerEducation(
                education_id=str(uuid4()),
                institution=institution,
                degree=degree,
                years=years,
                description=description,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return self._career_education_to_dict(row)

    async def update_career_education(
        self, education_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update an education entry. Returns None when not found."""
        async with self._session() as session:
            row = await session.get(CareerEducation, education_id)
            if row is None:
                return None
            for key in ("institution", "degree", "years", "description"):
                if key in updates:
                    setattr(row, key, updates[key])
            row.updated_at = _now()
            await session.commit()
            return self._career_education_to_dict(row)

    async def delete_career_education(self, education_id: str) -> bool:
        """Delete an education entry. Returns False when not found."""
        async with self._session() as session:
            row = await session.get(CareerEducation, education_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def list_career_projects(self) -> list[dict[str, Any]]:
        """List project nodes in insertion order (chronology matters)."""
        async with self._session() as session:
            result = await session.execute(select(CareerProject))
            return [self._career_project_to_dict(row) for row in result.scalars().all()]

    async def get_career_project(self, project_id: str) -> dict[str, Any] | None:
        """Return a single project node or ``None``."""
        async with self._session() as session:
            result = await session.execute(
                select(CareerProject).where(CareerProject.project_id == project_id)
            )
            row = result.scalar_one_or_none()
            return self._career_project_to_dict(row) if row else None

    async def create_career_project(
        self,
        name: str,
        role: str | None = None,
        years: str | None = None,
        github: str | None = None,
        website: str | None = None,
        description: list[str] | None = None,
        languages: list[str] | None = None,
        readme: str | None = None,
        status: str = "completed",
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Create a project node."""
        now = _now()
        async with self._session() as session:
            row = CareerProject(
                project_id=str(uuid4()),
                name=name,
                role=role,
                years=years,
                github=github,
                website=website,
                description=description or [],
                languages=languages or [],
                readme=readme,
                status=status,
                attachments=attachments or [],
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return self._career_project_to_dict(row)

    async def update_career_project(
        self, project_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update a project node. Returns None when not found."""
        async with self._session() as session:
            row = await session.get(CareerProject, project_id)
            if row is None:
                return None
            for key in (
                "name",
                "role",
                "years",
                "github",
                "website",
                "description",
                "languages",
                "readme",
                "status",
                "attachments",
            ):
                if key in updates:
                    setattr(row, key, updates[key])
            row.updated_at = _now()
            await session.commit()
            return self._career_project_to_dict(row)

    async def delete_career_project(self, project_id: str) -> bool:
        """Delete a project node and its skill edges. Returns False when not found."""
        async with self._session() as session:
            row = await session.get(CareerProject, project_id)
            if row is None:
                return False
            await session.execute(
                delete(CareerEntrySkill).where(
                    CareerEntrySkill.entry_type == "project",
                    CareerEntrySkill.entry_key == project_id,
                )
            )
            await session.delete(row)
            await session.commit()
            return True

    async def list_career_achievements(self) -> list[dict[str, Any]]:
        """List achievement nodes in insertion order."""
        async with self._session() as session:
            result = await session.execute(select(CareerAchievement))
            return [
                self._career_achievement_to_dict(row) for row in result.scalars().all()
            ]

    async def create_career_achievement(
        self,
        title: str,
        description: str | None = None,
        date: str | None = None,
    ) -> dict[str, Any]:
        """Create an achievement node."""
        now = _now()
        async with self._session() as session:
            row = CareerAchievement(
                achievement_id=str(uuid4()),
                title=title,
                description=description,
                date=date,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            await session.commit()
            return self._career_achievement_to_dict(row)

    async def update_career_achievement(
        self, achievement_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Update an achievement node. Returns None when not found."""
        async with self._session() as session:
            row = await session.get(CareerAchievement, achievement_id)
            if row is None:
                return None
            for key in ("title", "description", "date"):
                if key in updates:
                    setattr(row, key, updates[key])
            row.updated_at = _now()
            await session.commit()
            return self._career_achievement_to_dict(row)

    async def delete_career_achievement(self, achievement_id: str) -> bool:
        """Delete an achievement node. Returns False when not found."""
        async with self._session() as session:
            row = await session.get(CareerAchievement, achievement_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    # -- Career entry-skill edges -------------------------------------------

    async def list_career_entry_skills(
        self,
        entry_type: str | None = None,
        entry_key: str | None = None,
    ) -> list[dict[str, Any]]:
        """List skill edges, optionally filtered by entry type/key."""
        async with self._session() as session:
            statement = select(CareerEntrySkill)
            if entry_type is not None:
                statement = statement.where(
                    CareerEntrySkill.entry_type == entry_type
                )
            if entry_key is not None:
                statement = statement.where(
                    CareerEntrySkill.entry_key == entry_key
                )
            result = await session.execute(statement)
            return [
                self._career_entry_skill_to_dict(row) for row in result.scalars().all()
            ]

    async def set_career_entry_skills(
        self, entry_type: str, entry_key: str, skill_names: list[str]
    ) -> None:
        """Replace the skill edges for one entry (deduped, case-insensitive).

        Edges for the entry that are not in ``skill_names`` are removed, so
        callers can safely pass the complete desired list.
        """
        names = list(dict.fromkeys(name.strip() for name in skill_names if name.strip()))
        async with self._session() as session:
            await session.execute(
                delete(CareerEntrySkill).where(
                    CareerEntrySkill.entry_type == entry_type,
                    CareerEntrySkill.entry_key == entry_key,
                )
            )
            for name in names:
                session.add(
                    CareerEntrySkill(
                        entry_id=str(uuid4()),
                        entry_type=entry_type,
                        entry_key=entry_key,
                        skill_name=name,
                        created_at=_now(),
                    )
                )
            await session.commit()

    async def prune_career_experience_edges(self, valid_indices: set[int]) -> None:
        """Drop skill edges whose experience index no longer exists.

        ``valid_indices`` are the surviving indices into the profile's
        ``work_experience`` list; anything else is an orphan from a deleted
        or reordered row and must not keep pointing at a shifted position.
        """
        async with self._session() as session:
            result = await session.execute(
                select(CareerEntrySkill).where(
                    CareerEntrySkill.entry_type == "experience"
                )
            )
            for row in result.scalars().all():
                try:
                    index = int(row.entry_key)
                except ValueError:
                    continue
                if index not in valid_indices:
                    await session.delete(row)
            await session.commit()

    # -- Encrypted API key store (sync; read on the LLM hot path) -----------

    def get_api_key_ciphertexts(self) -> dict[str, str]:
        """Return ``{provider: ciphertext}`` for all stored keys (sync)."""
        with self._sync() as session:
            rows = session.execute(select(ApiKey)).scalars().all()
            return {row.provider: row.ciphertext for row in rows}

    def set_api_key_ciphertext(self, provider: str, ciphertext: str) -> None:
        """Upsert one provider's ciphertext (sync)."""
        with self._sync() as session:
            row = session.get(
                ApiKey, {"user_id": get_user_id() or "local", "provider": provider}
            )
            if row is None:
                session.add(
                    ApiKey(provider=provider, ciphertext=ciphertext, updated_at=_now())
                )
            else:
                row.ciphertext = ciphertext
                row.updated_at = _now()
            session.commit()

    def delete_api_key(self, provider: str) -> None:
        """Delete one provider's key (sync)."""
        with self._sync() as session:
            row = session.get(
                ApiKey, {"user_id": get_user_id() or "local", "provider": provider}
            )
            if row is not None:
                session.delete(row)
                session.commit()

    def clear_api_keys(self) -> None:
        """Delete all stored keys (sync)."""
        with self._sync() as session:
            session.execute(delete(ApiKey))
            session.commit()

    def replace_api_keys(self, ciphertexts: dict[str, str]) -> None:
        """Atomically replace the whole key store (clear + insert in one txn).

        A single transaction means a failure mid-write can't leave the store
        half-cleared and wipe a user's previously saved keys.
        """
        with self._sync() as session:
            session.execute(delete(ApiKey))
            now = _now()
            for provider, ciphertext in ciphertexts.items():
                if ciphertext:
                    session.add(
                        ApiKey(provider=provider, ciphertext=ciphertext, updated_at=now)
                    )
            session.commit()

    def get_api_key_rows(self) -> list[dict[str, Any]]:
        """All api_keys rows with owner attribution (plan §5.5 step 3).

        Unlike :meth:`get_api_key_ciphertexts` this is a list of rows (two
        users may share a provider under the composite PK) and carries
        ``user_id`` so ``decrypt_any`` can pick the right key format per row
        — identity-independent, which is what the lifespan backfill needs.
        """
        with self._sync() as session:
            rows = session.execute(select(ApiKey)).scalars().all()
            return [
                {
                    "provider": row.provider,
                    "user_id": row.user_id,
                    "ciphertext": row.ciphertext,
                }
                for row in rows
            ]

    async def reencrypt_api_key_row(
        self, provider: str, user_id: str, ciphertext: str
    ) -> None:
        """Swap one row's ciphertext, keyed explicitly on (provider, user_id).

        Used by the §5.5 backfill where no ContextVar identity exists: the
        upsert path would default ``user_id`` to ``'local'`` and create a
        phantom row instead of updating the owner's.
        """
        async with self._session() as session:
            await session.execute(
                update(ApiKey)
                .where(ApiKey.provider == provider, ApiKey.user_id == user_id)
                .values(ciphertext=ciphertext, updated_at=_now())
            )
            await session.commit()

    # -- Skill resources (UI cache for learning links) -----------------------

    async def get_skill_resources(self, skill: str) -> dict[str, Any] | None:
        """Get cached learning resources for a skill (case-insensitive)."""
        async with self._session() as session:
            result = await session.execute(
                select(SkillResource).where(
                    func.lower(SkillResource.skill) == skill.lower()
                )
            )
            row = result.scalars().first()
            if row is None:
                return None
            return {
                "skill": row.skill,
                "resources": row.resources or [],
                "retrieved_at": row.retrieved_at,
            }

    async def save_skill_resources(
        self, skill: str, resources: list[dict[str, Any]]
    ) -> None:
        """Upsert verified learning resources for a skill."""
        async with self._session() as session:
            result = await session.execute(
                select(SkillResource).where(
                    func.lower(SkillResource.skill) == skill.lower()
                )
            )
            row = result.scalars().first()
            now = _now()
            if row is None:
                session.add(
                    SkillResource(
                        skill_id=str(uuid4()),
                        skill=skill,
                        resources=resources,
                        retrieved_at=now,
                    )
                )
            else:
                row.resources = resources
                row.retrieved_at = now
            await session.commit()

    # -- Stats / maintenance ------------------------------------------------

    async def get_stats(self) -> dict[str, Any]:
        """Get database statistics."""
        async with self._session() as session:
            resumes = await session.scalar(select(func.count()).select_from(Resume))
            jobs = await session.scalar(select(func.count()).select_from(Job))
            improvements = await session.scalar(
                select(func.count()).select_from(Improvement)
            )
            master = await session.execute(
                select(func.count()).select_from(Resume).where(Resume.is_master.is_(True))
            )
            master_resume_count = int(master.scalar_one() or 0)
            return {
                "total_resumes": int(resumes or 0),
                "total_jobs": int(jobs or 0),
                "total_improvements": int(improvements or 0),
                "has_master_resume": master_resume_count > 0,
                "master_resume_count": master_resume_count,
            }

    async def stamp_legacy_rows(
        self, target_user_id: str, *, include_null: bool = True
    ) -> tuple[int, int]:
        """Claim legacy ``user_id`` values ('local'/NULL) for ``target_user_id`` (§5.5).

        Idempotent: rows already owned by ``target`` never match the predicate,
        so re-running at every auth-enabled boot is cheap (one statement per
        scoped table). ``include_null=False`` stamps only ``'local'`` rows and
        returns the number of ambiguous NULL rows left untouched.

        On a per-user UNIQUE clash (the target already owns an equal key) the
        bulk statement is retried row-by-row under savepoints so only the
        actually-conflicting legacy rows are skipped — a legacy duplicate must
        never crash the boot.
        """
        stamped = 0
        null_left = 0
        skipped = 0
        async with self._session() as session:
            for model in SCOPED_MODELS:
                predicates = [model.user_id == "local"]
                if include_null:
                    predicates.append(model.user_id.is_(None))
                predicate = or_(*predicates)
                if not include_null:
                    null_left += int(
                        (
                            await session.execute(
                                select(func.count())
                                .select_from(model)
                                .where(model.user_id.is_(None))
                            )
                        ).scalar_one()
                    )
                try:
                    result = await session.execute(
                        update(model).where(predicate).values(user_id=target_user_id)
                    )
                    await session.commit()
                    stamped += int(result.rowcount or 0)
                except IntegrityError:
                    await session.rollback()
                    rows = (
                        await session.execute(select(model).where(predicate))
                    ).scalars().all()
                    pk_cols = list(model.__mapper__.primary_key)
                    for row in rows:
                        pk_clause = and_(*(c == getattr(row, c.key) for c in pk_cols))
                        try:
                            async with session.begin_nested():
                                await session.execute(
                                    update(model)
                                    .where(pk_clause)
                                    .values(user_id=target_user_id)
                                )
                            stamped += 1
                        except IntegrityError:
                            skipped += 1
                    await session.commit()
        if skipped:
            logger.warning(
                "stamp: %d legacy rows kept un-stamped (unique clash with %s)",
                skipped,
                target_user_id,
            )
        return stamped, null_left

    async def reset_database(self) -> None:
        """Reset by truncating user-document tables and clearing uploads.

        Clears resumes/jobs/improvements **and** tracker applications (leaving
        orphaned cards after a full data reset would be a bug). Encrypted
        ``api_keys`` are preserved — matching the pre-existing behavior where a
        reset never wiped the user's stored credentials.
        """
        async with self._session() as session:
            await session.execute(delete(Application))
            await session.execute(delete(Improvement))
            await session.execute(delete(Job))
            await session.execute(delete(Resume))
            await session.execute(delete(CareerProfile))
            await session.execute(delete(CareerSkill))
            await session.execute(delete(CareerCertification))
            await session.execute(delete(CareerEducation))
            await session.execute(delete(CareerProject))
            await session.execute(delete(CareerAchievement))
            await session.execute(delete(CareerEntrySkill))
            await session.execute(delete(SkillResource))
            await session.commit()

        # Fresh DB: restart the caller's onboarding flag too, so the
        # first-run wizard offers itself again (mirrors the client-side
        # resetOnboarding() in Settings). Auth-off has no row - skip.
        from app.auth.context import get_user_id
        from app.config import settings as _settings

        uid = get_user_id() if _settings.auth_enabled else None
        if uid:
            await self.update_user(uid, is_completed=False)

        # Auth on: only this identity's subdir (another account's files are
        # never touched). Auth off: the legacy flat root, byte-for-byte.
        from app.uploads import user_uploads_dir

        uploads_dir = user_uploads_dir()
        if uploads_dir.exists():
            shutil.rmtree(uploads_dir)
            uploads_dir.mkdir(parents=True, exist_ok=True)

    # -- scraped jobs (drafts) -----------------------------------------------

    async def save_scraped_jobs(
        self, search_id: str, resume_id: str, jobs: list[dict[str, Any]]
    ) -> int:
        """Bulk-save scraped job listings. Returns count saved.

        Each job gets deterministic TAYLOR metadata (role family, seniority,
        required/preferred skills) extracted from its description at save
        time; the LLM upgrade can run on-demand via job-intel.
        """
        from app.models import ScrapedJob
        from app.services.skill_ontology import extract_requirements

        saved = 0
        async with self._session() as session:
            for job_data in jobs:
                existing = await session.execute(
                    select(ScrapedJob).where(
                        ScrapedJob.url == job_data.get("url", ""),
                        ScrapedJob.search_id == search_id,
                    )
                )
                if existing.first():
                    continue

                description = job_data.get("description")
                metadata: dict[str, Any] = {}
                if description:
                    try:
                        metadata = extract_requirements(str(description))
                    except Exception:
                        metadata = {}

                job = ScrapedJob(
                    job_id=str(uuid4()),
                    search_id=search_id,
                    resume_id=resume_id,
                    title=job_data.get("title", ""),
                    company=job_data.get("company", ""),
                    location=job_data.get("location", ""),
                    url=job_data.get("url", ""),
                    source=job_data.get("source", ""),
                    description=description,
                    posted_date=job_data.get("posted_date"),
                    relevance_score=job_data.get("relevance_score", 0.0),
                    remote=job_data.get("remote", False),
                    easy_apply=job_data.get("easy_apply", False),
                    job_type=job_data.get("job_type"),
                    experience_level=job_data.get("experience_level"),
                    salary=job_data.get("salary"),
                    languages=job_data.get("languages", []),
                    metadata_json=json.dumps(metadata) if metadata else None,
                )
                session.add(job)
                saved += 1
            await session.commit()
        return saved

    async def get_scraped_job(self, job_id: str) -> dict[str, Any] | None:
        """Get a single scraped job draft by ID."""
        from app.models import ScrapedJob

        async with self._session() as session:
            row = await session.get(ScrapedJob, job_id)
            if row is None:
                return None
            return {
                "job_id": row.job_id,
                "title": row.title,
                "company": row.company,
                "description": row.description,
                "experience_level": row.experience_level,
            }

    async def get_scraped_jobs(
        self, resume_id: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Get all scraped job drafts for a resume."""
        from app.models import ScrapedJob

        async with self._session() as session:
            result = await session.execute(
                select(ScrapedJob)
                .where(ScrapedJob.resume_id == resume_id)
                .order_by(ScrapedJob.created_at.desc())
                .limit(limit)
            )
            rows = result.scalars().all()
            return [
                {
                    "job_id": row.job_id,
                    "search_id": row.search_id,
                    "title": row.title,
                    "company": row.company,
                    "location": row.location,
                    "url": row.url,
                    "source": row.source,
                    "description": row.description,
                    "posted_date": row.posted_date,
                    "relevance_score": row.relevance_score,
                    "remote": row.remote,
                    "easy_apply": row.easy_apply,
                    "job_type": row.job_type,
                    "experience_level": row.experience_level,
                    "salary": row.salary,
                    "languages": row.languages,
                    "applied": row.applied,
                    "applied_resume_id": row.applied_resume_id,
                    "archived": row.archived,
                    "metadata": (
                        json.loads(row.metadata_json) if row.metadata_json else None
                    ),
                    "created_at": row.created_at,
                }
                for row in rows
            ]

    async def list_scraped_jobs_for_analysis(self) -> list[dict[str, Any]]:
        """List all non-archived scraped jobs across resumes (career analysis).

        Powers the skill-ROI engine and career-memory aggregation; archived
        drafts are excluded because the user has already dismissed them.
        """
        from app.models import ScrapedJob

        async with self._session() as session:
            result = await session.execute(
                select(ScrapedJob)
                .where(ScrapedJob.archived == False)  # noqa: E712
                .order_by(ScrapedJob.created_at.desc())
            )
            rows = result.scalars().all()
            return [
                {
                    "job_id": row.job_id,
                    "title": row.title,
                    "company": row.company,
                    "location": row.location,
                    "description": row.description,
                    "salary": row.salary,
                    "experience_level": row.experience_level,
                    "job_type": row.job_type,
                    "languages": row.languages,
                }
                for row in rows
            ]

    async def delete_scraped_job(self, job_id: str) -> bool:
        """Delete a single scraped job draft."""
        from app.models import ScrapedJob

        async with self._session() as session:
            result = await session.execute(
                delete(ScrapedJob).where(ScrapedJob.job_id == job_id)
            )
            await session.commit()
            return result.rowcount > 0

    async def clear_scraped_jobs(self, resume_id: str) -> int:
        """Delete all non-archived scraped job drafts for a resume."""
        from app.models import ScrapedJob

        async with self._session() as session:
            result = await session.execute(
                delete(ScrapedJob).where(
                    ScrapedJob.resume_id == resume_id,
                    ScrapedJob.archived == False,  # noqa: E712
                )
            )
            await session.commit()
            return result.rowcount

    async def set_scraped_job_archived(self, job_id: str, archived: bool) -> bool:
        """Set the archived flag on a scraped job draft."""
        from app.models import ScrapedJob

        async with self._session() as session:
            result = await session.execute(
                select(ScrapedJob).where(ScrapedJob.job_id == job_id)
            )
            row = result.scalar_one_or_none()
            if not row:
                return False
            row.archived = archived
            await session.commit()
            return True

    async def mark_scraped_job_applied(self, job_id: str, resume_id: str) -> bool:
        """Mark a scraped job draft as applied with the tailored resume ID."""
        from app.models import ScrapedJob

        async with self._session() as session:
            result = await session.execute(
                select(ScrapedJob).where(ScrapedJob.job_id == job_id)
            )
            row = result.scalar_one_or_none()
            if not row:
                return False
            row.applied = True
            row.applied_resume_id = resume_id
            await session.commit()
            return True

    # ------------------------------------------------------------------
    # RAG embedding helpers
    # ------------------------------------------------------------------

    async def get_unembedded_resumes(self) -> list[dict[str, Any]]:
        """Return resumes with no embedding stored."""
        from app.models import Resume as ResumeModel
        async with self._session() as session:
            result = await session.execute(
                select(ResumeModel).where(ResumeModel.embedding.is_(None))
            )
            return [self._resume_to_dict(row) for row in result.scalars().all()]

    async def get_unembedded_jobs(self) -> list[dict[str, Any]]:
        """Return scraped jobs with no embedding stored."""
        from app.models import ScrapedJob
        async with self._session() as session:
            result = await session.execute(
                select(ScrapedJob).where(ScrapedJob.embedding.is_(None))
            )
            return [self._scraped_job_to_dict(row) for row in result.scalars().all()]

    async def get_unembedded_memories(self) -> list[dict[str, Any]]:
        """Return active chat memories with no embedding stored."""
        from app.models import ChatMemory
        async with self._session() as session:
            result = await session.execute(
                select(ChatMemory).where(
                    ChatMemory.active == True,  # noqa: E712
                    ChatMemory.embedding.is_(None),
                )
            )
            return [self._chat_memory_to_dict(row) for row in result.scalars().all()]

    async def get_unembedded_skills(self) -> list[dict[str, Any]]:
        """Return career skills with no embedding stored."""
        from app.models import CareerSkill
        async with self._session() as session:
            result = await session.execute(
                select(CareerSkill).where(CareerSkill.embedding.is_(None))
            )
            return [self._career_skill_to_dict(row) for row in result.scalars().all()]

    async def update_resume_embedding(self, resume_id: str, embedding_json: str) -> None:
        """Store a JSON-serialized embedding vector on a resume."""
        from app.models import Resume as ResumeModel
        async with self._session() as session:
            row = await session.get(ResumeModel, resume_id)
            if row:
                row.embedding = embedding_json
                row.updated_at = _now()
                await session.commit()

    async def update_job_embedding(self, job_id: str, embedding_json: str) -> None:
        """Store a JSON-serialized embedding vector on a scraped job."""
        from app.models import ScrapedJob
        async with self._session() as session:
            row = await session.get(ScrapedJob, job_id)
            if row:
                row.embedding = embedding_json
                await session.commit()

    async def update_memory_embedding(self, memory_id: str, embedding_json: str) -> None:
        """Store a JSON-serialized embedding vector on a chat memory."""
        from app.models import ChatMemory
        async with self._session() as session:
            row = await session.get(ChatMemory, memory_id)
            if row:
                row.embedding = embedding_json
                await session.commit()

    async def update_skill_embedding(self, skill_id: str, embedding_json: str) -> None:
        """Store a JSON-serialized embedding vector on a career skill."""
        from app.models import CareerSkill
        async with self._session() as session:
            row = await session.get(CareerSkill, skill_id)
            if row:
                row.embedding = embedding_json
                row.updated_at = _now()
                await session.commit()

    async def get_stale_resumes(self) -> list[dict[str, Any]]:
        """Return resumes where updated_at > embedded_at (content changed)."""
        from app.models import Resume as ResumeModel
        async with self._session() as session:
            result = await session.execute(
                select(ResumeModel).where(
                    ResumeModel.embedding.isnot(None),
                    ResumeModel.updated_at > ResumeModel.created_at,
                )
            )
            return [self._resume_to_dict(row) for row in result.scalars().all()]

    # ── MCP Server CRUD ──────────────────────────────────────────────

    async def create_mcp_server(self, server_id: str, name: str, url: str | None = None,
                                 transport: str = "streamable-http", server_kind: str = "remote",
                                 display_name: str | None = None, user_id: str | None = None) -> dict[str, Any]:
        """Register a new MCP server."""
        from app.models import MCPServer
        now = _now()
        async with self._session() as session:
            row = MCPServer(
                server_id=server_id, name=name, display_name=display_name or name,
                url=url, transport=transport, server_kind=server_kind,
                user_id=user_id, created_at=now, updated_at=now,
            )
            session.add(row)
            await session.commit()
            return self._mcp_server_to_dict(row)

    async def get_mcp_server(self, server_id: str) -> dict[str, Any] | None:
        """Get a single MCP server by ID."""
        from app.models import MCPServer
        async with self._session() as session:
            row = await session.get(MCPServer, server_id)
            return self._mcp_server_to_dict(row) if row else None

    async def get_mcp_server_by_name(self, name: str) -> dict[str, Any] | None:
        """Get a single MCP server by name."""
        from app.models import MCPServer
        async with self._session() as session:
            result = await session.execute(
                select(MCPServer).where(MCPServer.name == name)
            )
            row = result.scalar_one_or_none()
            return self._mcp_server_to_dict(row) if row else None

    async def list_mcp_servers(self) -> list[dict[str, Any]]:
        """List all registered MCP servers."""
        from app.models import MCPServer
        async with self._session() as session:
            result = await session.execute(select(MCPServer))
            return [self._mcp_server_to_dict(row) for row in result.scalars().all()]

    async def update_mcp_server(self, server_id: str, **fields: Any) -> bool:
        """Update MCP server fields (non-None values only)."""
        from app.models import MCPServer
        now = _now()
        async with self._session() as session:
            row = await session.get(MCPServer, server_id)
            if not row:
                return False
            for key, val in fields.items():
                if val is not None and hasattr(row, key):
                    setattr(row, key, val)
            row.updated_at = now
            await session.commit()
            return True

    async def delete_mcp_server(self, server_id: str) -> bool:
        """Delete an MCP server and its credentials."""
        from app.models import MCPCredential, MCPServer
        async with self._session() as session:
            await session.execute(
                delete(MCPCredential).where(MCPCredential.server_id == server_id)
            )
            row = await session.get(MCPServer, server_id)
            if not row:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def get_mcp_servers_for_reliability(self) -> list[dict[str, Any]]:
        """Return MCP servers with their reliability stats for the ranker."""
        from app.models import MCPServer, ToolUsageStats
        async with self._session() as session:
            result = await session.execute(
                select(MCPServer).where(MCPServer.enabled == True)
            )
            servers = []
            for row in result.scalars().all():
                d = self._mcp_server_to_dict(row)
                stats = await session.execute(
                    select(ToolUsageStats).where(ToolUsageStats.tool_name == row.server_id)
                )
                stats_row = stats.scalar_one_or_none()
                if stats_row:
                    d["reliability"] = {
                        "total_calls": stats_row.total_calls,
                        "successful_calls": stats_row.successful_calls,
                        "avg_latency_ms": stats_row.avg_latency_ms,
                    }
                servers.append(d)
            return servers

    # ── MCP Credential CRUD ──────────────────────────────────────────

    async def create_mcp_credential(self, credential_id: str, server_id: str,
                                     auth_type: str, auth_config_encrypted: str) -> dict[str, Any]:
        """Store an encrypted MCP credential."""
        from app.models import MCPCredential
        now = _now()
        async with self._session() as session:
            row = MCPCredential(
                credential_id=credential_id, server_id=server_id,
                auth_type=auth_type, auth_config=auth_config_encrypted,
                created_at=now, updated_at=now,
            )
            session.add(row)
            await session.commit()
            return {"credential_id": credential_id, "server_id": server_id,
                    "auth_type": auth_type, "created_at": now, "updated_at": now}

    async def get_mcp_credential(self, credential_id: str) -> dict[str, Any] | None:
        """Get a single MCP credential by ID."""
        from app.models import MCPCredential
        async with self._session() as session:
            row = await session.get(MCPCredential, credential_id)
            if not row:
                return None
            return {"credential_id": row.credential_id, "server_id": row.server_id,
                    "auth_type": row.auth_type, "auth_config": row.auth_config,
                    "created_at": row.created_at, "updated_at": row.updated_at}

    async def get_mcp_credentials_for_server(self, server_id: str) -> list[dict[str, Any]]:
        """Get all credentials for an MCP server."""
        from app.models import MCPCredential
        async with self._session() as session:
            result = await session.execute(
                select(MCPCredential).where(MCPCredential.server_id == server_id)
            )
            return [{"credential_id": r.credential_id, "server_id": r.server_id,
                      "auth_type": r.auth_type, "auth_config": r.auth_config,
                      "created_at": r.created_at, "updated_at": r.updated_at}
                    for r in result.scalars().all()]

    async def delete_mcp_credential(self, credential_id: str) -> bool:
        """Delete an MCP credential."""
        from app.models import MCPCredential
        async with self._session() as session:
            row = await session.get(MCPCredential, credential_id)
            if not row:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def upsert_mcp_credential(
        self,
        credential_id: str,
        server_id: str,
        auth_type: str,
        auth_config_encrypted: str,
        **per_type_fields: Any,
    ) -> dict[str, Any]:
        """Store or update an MCP credential with per-type encrypted fields.

        If a credential with this ID already exists, updates it.
        Otherwise, creates a new one.
        """
        from app.models import MCPCredential
        now = _now()
        async with self._session() as session:
            row = await session.get(MCPCredential, credential_id)
            if row:
                row.auth_type = auth_type
                row.auth_config = auth_config_encrypted
                for key, val in per_type_fields.items():
                    if val is not None and hasattr(row, key):
                        setattr(row, key, val)
                row.updated_at = now
                await session.commit()
                return self._mcp_credential_to_dict(row)
            else:
                row = MCPCredential(
                    credential_id=credential_id,
                    server_id=server_id,
                    auth_type=auth_type,
                    auth_config=auth_config_encrypted,
                    created_at=now,
                    updated_at=now,
                )
                for key, val in per_type_fields.items():
                    if val is not None and hasattr(row, key):
                        setattr(row, key, val)
                session.add(row)
                await session.commit()
                return self._mcp_credential_to_dict(row)

    async def get_mcp_credential_for_server(self, server_id: str) -> dict[str, Any] | None:
        """Get the first credential for an MCP server."""
        from app.models import MCPCredential
        async with self._session() as session:
            result = await session.execute(
                select(MCPCredential).where(MCPCredential.server_id == server_id).limit(1)
            )
            row = result.scalar_one_or_none()
            return self._mcp_credential_to_dict(row) if row else None

    async def get_mcp_server_by_id_and_user(self, server_id: str, user_id: str) -> dict[str, Any] | None:
        """Get an MCP server with ownership check."""
        from app.models import MCPServer
        async with self._session() as session:
            row = await session.get(MCPServer, server_id)
            if not row:
                return None
            # Ownership check: server must belong to user or be unclaimed
            if row.user_id and row.user_id != user_id:
                return None
            return self._mcp_server_to_dict(row)

    async def list_mcp_servers_by_user(self, user_id: str) -> list[dict[str, Any]]:
        """List MCP servers owned by a specific user."""
        from app.models import MCPServer
        async with self._session() as session:
            result = await session.execute(
                select(MCPServer).where(
                    (MCPServer.user_id == user_id) | (MCPServer.user_id == None)
                )
            )
            return [self._mcp_server_to_dict(row) for row in result.scalars().all()]

    def _mcp_credential_to_dict(self, row: Any) -> dict[str, Any]:
        """Convert an MCPCredential row to a dict (no secrets)."""
        return {
            "credential_id": row.credential_id,
            "server_id": row.server_id,
            "auth_type": row.auth_type,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    # ── Tool Usage Stats CRUD ────────────────────────────────────────

    async def update_tool_usage(self, tool_name: str, success: bool, latency_ms: float,
                                 error_type: str | None = None) -> None:
        """Update tool usage stats (called after each tool execution)."""
        from app.models import ToolUsageStats
        now = _now()
        async with self._session() as session:
            result = await session.execute(
                select(ToolUsageStats).where(ToolUsageStats.tool_name == tool_name)
            )
            row = result.scalar_one_or_none()
            if row:
                row.total_calls += 1
                if success:
                    row.successful_calls += 1
                row.avg_latency_ms = (
                    (row.avg_latency_ms * (row.total_calls - 1) + latency_ms) / row.total_calls
                )
                row.last_used_at = now
                if not success and error_type:
                    row.last_error_at = now
                    row.last_error_type = error_type
                row.updated_at = now
            else:
                row = ToolUsageStats(
                    tool_name=tool_name, total_calls=1,
                    successful_calls=1 if success else 0,
                    avg_latency_ms=latency_ms, last_used_at=now,
                    last_error_at=now if not success else None,
                    last_error_type=error_type if not success else None,
                    created_at=now, updated_at=now,
                )
                session.add(row)
            await session.commit()

    async def get_tool_usage(self, tool_name: str) -> dict[str, Any] | None:
        """Get usage stats for a specific tool."""
        from app.models import ToolUsageStats
        async with self._session() as session:
            result = await session.execute(
                select(ToolUsageStats).where(ToolUsageStats.tool_name == tool_name)
            )
            row = result.scalar_one_or_none()
            if not row:
                return None
            return {
                "tool_name": row.tool_name, "total_calls": row.total_calls,
                "successful_calls": row.successful_calls, "avg_latency_ms": row.avg_latency_ms,
                "last_used_at": row.last_used_at, "last_error_at": row.last_error_at,
                "last_error_type": row.last_error_type,
            }

    async def list_tool_usage(self) -> list[dict[str, Any]]:
        """List usage stats for all tools."""
        from app.models import ToolUsageStats
        async with self._session() as session:
            result = await session.execute(select(ToolUsageStats))
            return [{"tool_name": r.tool_name, "total_calls": r.total_calls,
                      "successful_calls": r.successful_calls, "avg_latency_ms": r.avg_latency_ms,
                      "last_used_at": r.last_used_at, "last_error_at": r.last_error_at,
                      "last_error_type": r.last_error_type}
                    for r in result.scalars().all()]

    # ── MCP Tool CRUD ───────────────────────────────────────────────

    async def upsert_mcp_tool(
        self,
        tool_id: str,
        server_id: str,
        name: str,
        public_name: str,
        description: str = "",
        input_schema: str = "{}",
        last_discovered_at: str | None = None,
    ) -> dict[str, Any]:
        """Store or update an MCP tool."""
        from app.models import MCPTool
        now = _now()
        async with self._session() as session:
            # Try to find existing tool by server_id + name
            result = await session.execute(
                select(MCPTool).where(
                    MCPTool.server_id == server_id,
                    MCPTool.name == name,
                )
            )
            row = result.scalar_one_or_none()
            if row:
                row.public_name = public_name
                row.description = description
                row.input_schema = input_schema
                if last_discovered_at:
                    row.last_discovered_at = last_discovered_at
                row.updated_at = now
                await session.commit()
                return self._mcp_tool_to_dict(row)
            else:
                row = MCPTool(
                    id=tool_id,
                    server_id=server_id,
                    name=name,
                    public_name=public_name,
                    description=description,
                    input_schema=input_schema,
                    last_discovered_at=last_discovered_at,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
                await session.commit()
                return self._mcp_tool_to_dict(row)

    async def get_mcp_tool(self, tool_id: str) -> dict[str, Any] | None:
        """Get a single MCP tool by ID."""
        from app.models import MCPTool
        async with self._session() as session:
            row = await session.get(MCPTool, tool_id)
            return self._mcp_tool_to_dict(row) if row else None

    async def list_mcp_tools(self) -> list[dict[str, Any]]:
        """List all MCP tools."""
        from app.models import MCPTool
        async with self._session() as session:
            result = await session.execute(select(MCPTool))
            return [self._mcp_tool_to_dict(row) for row in result.scalars().all()]

    async def list_mcp_tools_for_server(self, server_id: str) -> list[dict[str, Any]]:
        """List MCP tools for a specific server."""
        from app.models import MCPTool
        async with self._session() as session:
            result = await session.execute(
                select(MCPTool).where(MCPTool.server_id == server_id)
            )
            return [self._mcp_tool_to_dict(row) for row in result.scalars().all()]

    async def list_enabled_mcp_tools(self) -> list[dict[str, Any]]:
        """List all enabled MCP tools."""
        from app.models import MCPTool
        async with self._session() as session:
            result = await session.execute(
                select(MCPTool).where(MCPTool.enabled == True)
            )
            return [self._mcp_tool_to_dict(row) for row in result.scalars().all()]

    async def update_mcp_tool(self, tool_id: str, **fields: Any) -> bool:
        """Update MCP tool fields (non-None values only)."""
        from app.models import MCPTool
        now = _now()
        async with self._session() as session:
            row = await session.get(MCPTool, tool_id)
            if not row:
                return False
            for key, val in fields.items():
                if val is not None and hasattr(row, key):
                    setattr(row, key, val)
            row.updated_at = now
            await session.commit()
            return True

    async def delete_mcp_tools_for_server(self, server_id: str) -> int:
        """Delete all MCP tools for a server. Returns count deleted."""
        from app.models import MCPTool
        async with self._session() as session:
            result = await session.execute(
                select(MCPTool).where(MCPTool.server_id == server_id)
            )
            rows = result.scalars().all()
            count = len(rows)
            for row in rows:
                await session.delete(row)
            await session.commit()
            return count

    def _mcp_tool_to_dict(self, row: Any) -> dict[str, Any]:
        """Convert an MCPTool ORM row to a plain dict."""
        return {
            "id": row.id,
            "server_id": row.server_id,
            "name": row.name,
            "public_name": row.public_name,
            "description": row.description,
            "input_schema": row.input_schema,
            "enabled": row.enabled,
            "last_discovered_at": row.last_discovered_at,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    def _mcp_server_to_dict(self, row: Any) -> dict[str, Any]:
        """Convert an MCPServer ORM row to a plain dict."""
        return {
            "server_id": row.server_id, "name": row.name,
            "display_name": row.display_name, "url": row.url,
            "transport": row.transport,
            "server_kind": getattr(row, "server_kind", "remote"),
            "enabled": row.enabled, "status": row.status,
            "error_message": row.error_message,
            "last_error_code": getattr(row, "last_error_code", None),
            "tools_json": row.tools_json,
            "last_connected_at": row.last_connected_at,
            "health_last_success": row.health_last_success,
            "health_last_failure": row.health_last_failure,
            "health_consecutive_failures": row.health_consecutive_failures,
            "health_avg_latency_ms": row.health_avg_latency_ms,
            "health_total_calls": row.health_total_calls,
            "health_success_calls": row.health_success_calls,
            "created_at": row.created_at, "updated_at": row.updated_at,
            "user_id": getattr(row, "user_id", None),
        }

    async def career_data_fingerprint(self) -> str:
        """Fingerprint of every table feeding the career-memory bundle.

        Any write that affects the memory (applications, scraped jobs, career
        profile/skills/certifications, contacts, resumes, API keys) changes the
        row counts or the latest ``updated_at``, so the stamp changes and the
        in-process career caches rebuild. Queries go through the ORM models
        (row count + latest timestamp, preferring ``updated_at`` when the
        table has it) so tables without an ``updated_at`` column still count.
        """
        from app.models import (  # local import: avoids module-cycle surprises
            ApiKey,
            Application,
            CareerAchievement,
            CareerCertification,
            CareerEducation,
            CareerEntrySkill,
            CareerProfile,
            CareerProject,
            CareerSkill,
            Contact,
            Resume,
            ScrapedJob,
        )

        table_models = (
            ("applications", Application, "updated_at"),
            ("scraped_jobs", ScrapedJob, "created_at"),
            ("career_profiles", CareerProfile, "updated_at"),
            ("career_skills", CareerSkill, "updated_at"),
            ("career_certifications", CareerCertification, "updated_at"),
            ("career_education", CareerEducation, "updated_at"),
            ("career_projects", CareerProject, "updated_at"),
            ("career_achievements", CareerAchievement, "updated_at"),
            ("career_entry_skills", CareerEntrySkill, "created_at"),
            ("contacts", Contact, "updated_at"),
            ("resumes", Resume, "updated_at"),
            ("api_keys", ApiKey, "updated_at"),
        )
        parts: list[str] = []
        async with self._session() as session:
            for name, model, ts_col in table_models:
                count, latest = (
                    await session.execute(
                        select(func.count(), func.max(getattr(model, ts_col)))
                    )
                ).one()
                parts.append(f"{name}:{count}:{latest}")
        return hashlib.sha256("|".join(parts).encode()).hexdigest()


    # ------------------------------------------------------------------
    # Auth / identity (multi-user auth plan §5.1)
    #
    # Plain-dict contracts like the rest of the facade. ``_user_to_dict``
    # includes ``password_hash`` — it is for the auth layer's eyes only;
    # HTTP handlers must never serialize it.
    # ------------------------------------------------------------------

    def _user_to_dict(self, row: User) -> dict[str, Any]:
        return {
            "user_id": row.user_id,
            "email": row.email,
            "username": row.username,
            "password_hash": row.password_hash,
            "role": row.role,
            "status": row.status,
            "totp_secret_enc": row.totp_secret_enc,
            "totp_enabled": bool(row.totp_enabled),
            "failed_attempts": row.failed_attempts,
            "locked_until": row.locked_until,
            "email_verified_at": row.email_verified_at,
            "is_completed": bool(row.is_completed),
            "created_at": row.created_at,
            "last_login_at": row.last_login_at,
        }

    def _session_to_dict(self, row: UserSession) -> dict[str, Any]:
        return {
            "session_id": row.session_id,
            "user_id": row.user_id,
            "access_token_hash": row.access_token_hash,
            "prev_access_token_hash": row.prev_access_token_hash,
            "access_rotated_at": row.access_rotated_at,
            "family_id": row.family_id,
            "two_fa_passed": bool(row.two_fa_passed),
            "issued_at": row.issued_at,
            "expires_at": row.expires_at,
            "revoked_at": row.revoked_at,
            "user_agent": row.user_agent,
            "ip": row.ip,
        }

    # -- user_keys (sync: called from app.crypto inside encrypt/decrypt) --

    def get_user_key_sync(self, user_id: str) -> dict[str, Any] | None:
        with self._sync() as session:
            row = session.get(UserKey, user_id)
            if row is None:
                return None
            return {
                "user_id": row.user_id,
                "wrapped_dek": row.wrapped_dek,
                "kek_version": row.kek_version,
                "created_at": row.created_at,
                "rotated_at": row.rotated_at,
            }

    def put_user_key_sync(self, user_id: str, wrapped_dek: str, kek_version: int = 1) -> None:
        with self._sync() as session:
            row = session.get(UserKey, user_id)
            if row is None:
                session.add(UserKey(user_id=user_id, wrapped_dek=wrapped_dek, kek_version=kek_version))
            else:
                row.wrapped_dek = wrapped_dek
                row.kek_version = kek_version
                row.rotated_at = _now()
            session.commit()

    # -- users --

    async def count_users(self) -> int:
        async with self._session() as session:
            return int((await session.execute(select(func.count()).select_from(User))).scalar_one())

    async def list_users(self) -> list[dict[str, Any]]:
        """All users oldest-first. ``users`` is an auth table — never scoped."""
        async with self._session() as session:
            result = await session.execute(select(User).order_by(User.created_at))
            return [self._user_to_dict(row) for row in result.scalars().all()]

    async def create_user(
        self,
        *,
        email: str,
        username: str,
        password_hash: str | None = None,
        role: str = "member",
        status: str = "active",
    ) -> dict[str, Any]:
        # Stored casefolded: UNIQUE then enforces case-insensitive
        # uniqueness (the unique index is case-sensitive for TEXT).
        row = User(
            email=email.strip().casefold(),
            username=username.strip().casefold(),
            password_hash=password_hash,
            role=role,
            status=status,
        )
        async with self._session() as session:
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                raise ValueError("email_or_username_taken") from None
            await session.refresh(row)
            return self._user_to_dict(row)

    async def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        async with self._session() as session:
            row = await session.get(User, user_id)
            return self._user_to_dict(row) if row else None

    async def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        ident = email.strip().casefold()
        async with self._session() as session:
            result = await session.execute(select(User).where(User.email == ident))
            row = result.scalar_one_or_none()
            return self._user_to_dict(row) if row else None

    async def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        ident = username.strip().casefold()
        async with self._session() as session:
            result = await session.execute(select(User).where(User.username == ident))
            row = result.scalar_one_or_none()
            return self._user_to_dict(row) if row else None

    async def find_login_user(self, identifier: str) -> dict[str, Any] | None:
        """Resolve a login identifier (email OR username) casefolded."""
        ident = identifier.strip().casefold()
        async with self._session() as session:
            result = await session.execute(
                select(User).where((User.email == ident) | (User.username == ident))
            )
            row = result.scalar_one_or_none()
            return self._user_to_dict(row) if row else None

    async def find_owner_user(self) -> dict[str, Any] | None:
        """The owner-role account (platform admin), or None. Never scoped."""
        async with self._session() as session:
            result = await session.execute(select(User).where(User.role == "owner").limit(1))
            row = result.scalar_one_or_none()
            return self._user_to_dict(row) if row else None

    # -- GitHub connection (per-user field; plan §7) --
    # Deliberately outside _user_to_dict: the ciphertext never rides along
    # in auth/me or list responses.

    async def get_user_github(self, user_id: str) -> dict[str, Any] | None:
        async with self._session() as session:
            row = await session.get(User, user_id)
            if row is None or not row.github_token_enc:
                return None
            return {"token_enc": row.github_token_enc, "login": row.github_login}

    async def set_user_github(self, user_id: str, token_enc: str, login: str | None) -> bool:
        async with self._session() as session:
            row = await session.get(User, user_id)
            if row is None:
                return False
            row.github_token_enc = token_enc
            row.github_login = login
            await session.commit()
            return True

    async def clear_user_github(self, user_id: str) -> bool:
        async with self._session() as session:
            row = await session.get(User, user_id)
            if row is None:
                return False
            row.github_token_enc = None
            row.github_login = None
            await session.commit()
            return True

    async def update_user(self, user_id: str, **fields: Any) -> bool:
        """Update allowed user columns (whitelist).

        Values equal to :data:`_UNSET` are skipped; ``None`` is applied
        (used to clear ``locked_until`` / ``totp_secret_enc``).
        """
        allowed = {
            "password_hash",
            "role",
            "status",
            "totp_secret_enc",
            "totp_enabled",
            "failed_attempts",
            "locked_until",
            "email_verified_at",
            "is_completed",
            "last_login_at",
        }
        async with self._session() as session:
            row = await session.get(User, user_id)
            if row is None:
                return False
            for key, value in fields.items():
                if key not in allowed:
                    raise ValueError(f"column not allowed: {key}")
                if value is not _UNSET:
                    setattr(row, key, value)
            await session.commit()
            return True

    async def user_has_resume(self, user_id: str) -> bool:
        """True when the user owns at least one resume row (any status)."""
        async with self._session() as session:
            result = await session.execute(
                select(1).where(Resume.user_id == user_id).limit(1)
            )
            return result.first() is not None

    async def record_login_success(self, user_id: str) -> None:
        async with self._session() as session:
            row = await session.get(User, user_id)
            if row is None:
                return
            row.failed_attempts = 0
            row.locked_until = None
            row.last_login_at = _now()
            await session.commit()

    async def record_login_failure(self, user_id: str, locked_until: str | None = None) -> int:
        """Increment the failure counter; optionally set lockout expiry.
        Returns the new failure count."""
        async with self._session() as session:
            row = await session.get(User, user_id)
            if row is None:
                return 0
            row.failed_attempts = (row.failed_attempts or 0) + 1
            if locked_until is not None:
                row.locked_until = locked_until
            await session.commit()
            return int(row.failed_attempts)

    # -- identities (Google etc.) --

    async def get_identity(self, provider: str, provider_subject: str) -> dict[str, Any] | None:
        async with self._session() as session:
            result = await session.execute(
                select(Identity).where(
                    Identity.provider == provider,
                    Identity.provider_subject == provider_subject,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                return None
            return {
                "identity_id": row.identity_id,
                "user_id": row.user_id,
                "provider": row.provider,
                "provider_subject": row.provider_subject,
                "email": row.email,
                "created_at": row.created_at,
            }

    async def create_identity(
        self, user_id: str, provider: str, provider_subject: str, email: str | None = None
    ) -> dict[str, Any]:
        row = Identity(
            user_id=user_id,
            provider=provider,
            provider_subject=provider_subject,
            email=email,
        )
        async with self._session() as session:
            session.add(row)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                raise ValueError("identity_exists") from None
            await session.refresh(row)
            return {
                "identity_id": row.identity_id,
                "user_id": row.user_id,
                "provider": row.provider,
                "provider_subject": row.provider_subject,
                "email": row.email,
                "created_at": row.created_at,
            }

    async def list_identities(self, user_id: str) -> list[dict[str, Any]]:
        async with self._session() as session:
            result = await session.execute(
                select(Identity).where(Identity.user_id == user_id).order_by(Identity.created_at)
            )
            return [
                {
                    "identity_id": r.identity_id,
                    "user_id": r.user_id,
                    "provider": r.provider,
                    "provider_subject": r.provider_subject,
                    "email": r.email,
                    "created_at": r.created_at,
                }
                for r in result.scalars().all()
            ]

    # -- sessions --

    async def create_session(
        self,
        *,
        session_id: str,
        user_id: str,
        access_token_hash: str,
        family_id: str,
        two_fa_passed: bool,
        expires_at: str,
        user_agent: str | None = None,
        ip: str | None = None,
    ) -> dict[str, Any]:
        row = UserSession(
            session_id=session_id,
            user_id=user_id,
            access_token_hash=access_token_hash,
            family_id=family_id,
            two_fa_passed=two_fa_passed,
            expires_at=expires_at,
            user_agent=user_agent,
            ip=ip,
        )
        async with self._session() as session:
            session.add(row)
            await session.commit()
            return self._session_to_dict(row)

    async def get_session_by_access_hash(self, access_token_hash: str) -> dict[str, Any] | None:
        async with self._session() as session:
            result = await session.execute(
                select(UserSession).where(UserSession.access_token_hash == access_token_hash)
            )
            row = result.scalar_one_or_none()
            return self._session_to_dict(row) if row else None

    async def get_session_for_access(
        self, access_token_hash: str, *, grace_s: int = 0
    ) -> dict[str, Any] | None:
        """Resolve a presented access token to its session row.

        Current hash matches directly. A *replaced* (prev) hash is honored
        only while inside the rotation grace window — the race buffer for
        in-flight requests and parallel navigations (plan §4.1). Outside it:
        None ⇒ the old token is dead (strict rotation).
        """
        async with self._session() as session:
            result = await session.execute(
                select(UserSession).where(UserSession.access_token_hash == access_token_hash)
            )
            row = result.scalar_one_or_none()
            if row is None and grace_s > 0:
                result = await session.execute(
                    select(UserSession).where(
                        UserSession.prev_access_token_hash == access_token_hash
                    )
                )
                row = result.scalar_one_or_none()
                if row is not None:
                    cutoff = (
                        datetime.now(timezone.utc) - timedelta(seconds=grace_s)
                    ).isoformat()
                    if not row.access_rotated_at or row.access_rotated_at <= cutoff:
                        row = None
            return self._session_to_dict(row) if row else None

    async def get_session(self, session_id: str) -> dict[str, Any] | None:
        async with self._session() as session:
            row = await session.get(UserSession, session_id)
            return self._session_to_dict(row) if row else None

    async def upgrade_session_2fa(self, session_id: str) -> bool:
        """Atomic one-shot 2FA completion (partial → full session)."""
        async with self._session() as session:
            result = await session.execute(
                update(UserSession)
                .where(
                    UserSession.session_id == session_id,
                    UserSession.two_fa_passed.is_(False),
                    UserSession.revoked_at.is_(None),
                )
                .values(two_fa_passed=True)
            )
            await session.commit()
            return bool(result.rowcount)

    async def rotate_session_access(self, session_id: str, access_token_hash: str, expires_at: str) -> bool:
        """Swap in a fresh access token; the replaced hash becomes ``prev``
        (grace-window fallback) with a rotation timestamp."""
        async with self._session() as session:
            result = await session.execute(
                select(UserSession)
                .where(UserSession.session_id == session_id, UserSession.revoked_at.is_(None))
            )
            row = result.scalar_one_or_none()
            if row is None:
                return False
            prev_hash = row.access_token_hash
            result = await session.execute(
                update(UserSession)
                .where(UserSession.session_id == session_id, UserSession.revoked_at.is_(None))
                .values(
                    access_token_hash=access_token_hash,
                    prev_access_token_hash=prev_hash,
                    access_rotated_at=_now(),
                    expires_at=expires_at,
                )
            )
            await session.commit()
            return bool(result.rowcount)

    async def revoke_session(self, session_id: str) -> bool:
        async with self._session() as session:
            result = await session.execute(
                update(UserSession)
                .where(UserSession.session_id == session_id, UserSession.revoked_at.is_(None))
                .values(revoked_at=_now())
            )
            await session.commit()
            return bool(result.rowcount)

    async def revoke_family(self, family_id: str) -> int:
        """Revoke a session family (session + all its refresh tokens)."""
        now = _now()
        async with self._session() as session:
            sessions_res = await session.execute(
                update(UserSession)
                .where(UserSession.family_id == family_id, UserSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            tokens_res = await session.execute(
                update(RefreshToken)
                .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            await session.commit()
            return int(sessions_res.rowcount + tokens_res.rowcount)

    async def revoke_all_sessions_for_user(self, user_id: str, except_session_id: str | None = None) -> int:
        now = _now()
        async with self._session() as session:
            cond = [
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            ]
            if except_session_id is not None:
                cond.append(UserSession.session_id != except_session_id)
            sessions_res = await session.execute(
                update(UserSession).where(*cond).values(revoked_at=now)
            )
            # Revoke the refresh tokens of those families too.
            family_ids = [
                fid
                for (fid,) in (
                    await session.execute(
                        select(UserSession.family_id).where(
                            UserSession.user_id == user_id,
                            UserSession.revoked_at.isnot(None),
                        )
                    )
                ).all()
            ]
            revoked = int(sessions_res.rowcount)
            if family_ids:
                tokens_res = await session.execute(
                    update(RefreshToken)
                    .where(
                        RefreshToken.family_id.in_(family_ids),
                        RefreshToken.revoked_at.is_(None),
                    )
                    .values(revoked_at=now)
                )
                revoked += int(tokens_res.rowcount)
            await session.commit()
            return revoked

    async def list_active_sessions(self, user_id: str) -> list[dict[str, Any]]:
        now = _now()
        async with self._session() as session:
            result = await session.execute(
                select(UserSession).where(
                    UserSession.user_id == user_id,
                    UserSession.revoked_at.is_(None),
                    UserSession.expires_at > now,
                )
            )
            return [self._session_to_dict(r) for r in result.scalars().all()]

    # -- refresh tokens + single-use claim primitive --

    async def create_refresh_token(
        self,
        *,
        token_hash: str,
        session_id: str,
        family_id: str,
        user_id: str,
        expires_at: str,
    ) -> None:
        async with self._session() as session:
            session.add(
                RefreshToken(
                    token_hash=token_hash,
                    session_id=session_id,
                    family_id=family_id,
                    user_id=user_id,
                    expires_at=expires_at,
                )
            )
            await session.commit()

    async def get_refresh_token(self, token_hash: str) -> dict[str, Any] | None:
        async with self._session() as session:
            row = await session.get(RefreshToken, token_hash)
            if row is None:
                return None
            return {
                "token_hash": row.token_hash,
                "session_id": row.session_id,
                "family_id": row.family_id,
                "user_id": row.user_id,
                "expires_at": row.expires_at,
                "used_at": row.used_at,
                "replaced_by": row.replaced_by,
                "revoked_at": row.revoked_at,
                "created_at": row.created_at,
            }

    # Tables where usage state may be claimed atomically (plan §4.2).
    _CLAIMABLE_MODELS = {
        "refresh_tokens": RefreshToken,
        "auth_state": AuthState,
        "recovery_codes": RecoveryCode,
    }
    _CLAIMABLE_COLUMNS = {
        "refresh_tokens": "token_hash",
        "auth_state": "state_hash",
        "recovery_codes": "code_hash",
    }

    async def claim_row(
        self,
        table: str,
        column: str,
        value: str,
        *,
        now: str | None = None,
        replaced_by: str | None = None,
    ) -> str:
        """Atomically claim a single-use row (plan §4.2).

        Single conditional ``UPDATE … WHERE used_at IS NULL`` — PostgreSQL
        runs it atomically (row-locked); exactly one concurrent caller wins.

        Returns ``claimed | invalid | revoked | expired | reused``. ``reused``
        is the replay signal (internal only — callers surface a generic 401).
        """
        if (
            table not in self._CLAIMABLE_MODELS
            or column != self._CLAIMABLE_COLUMNS[table]
        ):
            raise ValueError(f"claim not allowed for {table}.{column}")
        model = self._CLAIMABLE_MODELS[table]
        now = now or _now()
        async with self._session() as session:
            conditions = [getattr(model, column) == value, getattr(model, "used_at").is_(None)]
            if table != "recovery_codes":
                conditions.append(getattr(model, "revoked_at").is_(None))
            if table in ("refresh_tokens", "auth_state"):
                conditions.append(getattr(model, "expires_at") > now)
            stmt = update(model).where(*conditions).values(used_at=now)
            if replaced_by is not None and hasattr(model, "replaced_by"):
                stmt = stmt.values(replaced_by=replaced_by)
            result = await session.execute(stmt)
            await session.commit()
            if result.rowcount == 1:
                return "claimed"

            # Lost the race — diagnose why (exactly one of these holds).
            row = (await session.execute(select(model).where(getattr(model, column) == value))).scalar_one_or_none()
            if row is None:
                return "invalid"
            if table != "recovery_codes" and row.revoked_at is not None:
                return "revoked"
            if row.used_at is not None:
                return "reused"
            if table in ("refresh_tokens", "auth_state") and row.expires_at <= now:
                return "expired"
            return "invalid"

    # -- recovery codes --

    async def create_recovery_codes(self, user_id: str, code_hashes: list[str]) -> None:
        async with self._session() as session:
            session.add_all(
                [RecoveryCode(user_id=user_id, code_hash=h) for h in code_hashes]
            )
            await session.commit()

    async def count_unused_recovery_codes(self, user_id: str) -> int:
        async with self._session() as session:
            count = (
                await session.execute(
                    select(func.count())
                    .select_from(RecoveryCode)
                    .where(RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None))
                )
            ).scalar_one()
            return int(count)

    async def claim_recovery_code(self, code_hash: str) -> str:
        return await self.claim_row("recovery_codes", "code_hash", code_hash)

    async def replace_recovery_codes(self, user_id: str, code_hashes: list[str]) -> None:
        """Invalidate the old set and insert the new one in one transaction."""
        async with self._session() as session:
            await session.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user_id))
            session.add_all([RecoveryCode(user_id=user_id, code_hash=h) for h in code_hashes])
            await session.commit()

    # -- auth_state (Google login + MCP OAuth) --

    async def create_auth_state(
        self,
        *,
        state_hash: str,
        kind: str,
        expires_at: str,
        user_id: str | None = None,
        server_id: str | None = None,
        payload_enc: str | None = None,
    ) -> None:
        async with self._session() as session:
            session.add(
                AuthState(
                    state_hash=state_hash,
                    kind=kind,
                    user_id=user_id,
                    server_id=server_id,
                    payload_enc=payload_enc,
                    expires_at=expires_at,
                )
            )
            await session.commit()

    async def get_auth_state(self, state_hash: str) -> dict[str, Any] | None:
        async with self._session() as session:
            row = await session.get(AuthState, state_hash)
            if row is None:
                return None
            return {
                "state_hash": row.state_hash,
                "kind": row.kind,
                "user_id": row.user_id,
                "server_id": row.server_id,
                "payload_enc": row.payload_enc,
                "expires_at": row.expires_at,
                "used_at": row.used_at,
                "revoked_at": row.revoked_at,
                "created_at": row.created_at,
            }

    async def claim_auth_state(self, state_hash: str) -> str:
        return await self.claim_row("auth_state", "state_hash", state_hash)

    async def revoke_auth_state(self, state_hash: str) -> bool:
        async with self._session() as session:
            result = await session.execute(
                update(AuthState)
                .where(AuthState.state_hash == state_hash, AuthState.revoked_at.is_(None))
                .values(revoked_at=_now())
            )
            await session.commit()
            return bool(result.rowcount)

    # -- auth events (audit trail) --

    async def record_auth_event(
        self,
        event: str,
        *,
        user_id: str | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
        detail: str | None = None,
    ) -> None:
        async with self._session() as session:
            session.add(
                AuthEvent(
                    event=event,
                    user_id=user_id,
                    ip=ip,
                    user_agent=user_agent,
                    detail=detail,
                )
            )
            await session.commit()

    async def list_auth_events(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        async with self._session() as session:
            result = await session.execute(
                select(AuthEvent)
                .where(AuthEvent.user_id == user_id)
                .order_by(AuthEvent.created_at.desc())
                .limit(limit)
            )
            return [
                {
                    "id": r.id,
                    "user_id": r.user_id,
                    "event": r.event,
                    "ip": r.ip,
                    "user_agent": r.user_agent,
                    "detail": r.detail,
                    "created_at": r.created_at,
                }
                for r in result.scalars().all()
            ]

    # -- user_settings --

    async def get_user_settings(self, user_id: str) -> dict[str, Any]:
        async with self._session() as session:
            row = await session.get(UserSetting, user_id)
            return dict(row.settings_json) if row is not None else {}

    async def put_user_settings(self, user_id: str, settings_map: dict[str, Any]) -> None:
        async with self._session() as session:
            row = await session.get(UserSetting, user_id)
            if row is None:
                session.add(UserSetting(user_id=user_id, settings_json=settings_map))
            else:
                row.settings_json = settings_map
                row.updated_at = _now()
            await session.commit()

    # -- user_settings (sync: called from the config read/write seams) --

    def get_user_settings_sync(self, user_id: str) -> dict[str, Any] | None:
        """Return the caller's settings row, or ``None`` when no row exists.

        ``None`` (row missing) is distinct from ``{}`` (row present but
        empty): readers fall back to the legacy config.json snapshot only
        for the former.
        """
        with self._sync() as session:
            row = session.get(UserSetting, user_id)
            return dict(row.settings_json) if row is not None else None

    def put_user_settings_sync(self, user_id: str, settings_map: dict[str, Any]) -> None:
        with self._sync() as session:
            row = session.get(UserSetting, user_id)
            if row is None:
                session.add(UserSetting(user_id=user_id, settings_json=settings_map))
            else:
                row.settings_json = settings_map
                row.updated_at = _now()
            session.commit()

    # -- linkedin_sessions --

    async def get_linkedin_session(self, user_id: str) -> dict[str, Any] | None:
        async with self._session() as session:
            row = await session.get(LinkedInSession, user_id)
            if row is None:
                return None
            return {
                "user_id": row.user_id,
                "li_at_enc": row.li_at_enc,
                "jsessionid_enc": row.jsessionid_enc,
                "updated_at": row.updated_at,
            }

    async def save_linkedin_session(
        self, user_id: str, li_at_enc: str, jsessionid_enc: str | None = None
    ) -> dict[str, Any]:
        async with self._session() as session:
            row = await session.get(LinkedInSession, user_id)
            now = _now()
            if row is None:
                row = LinkedInSession(
                    user_id=user_id,
                    li_at_enc=li_at_enc,
                    jsessionid_enc=jsessionid_enc,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.li_at_enc = li_at_enc
                row.jsessionid_enc = jsessionid_enc
                row.updated_at = now
            await session.commit()
            return {
                "user_id": row.user_id,
                "li_at_enc": row.li_at_enc,
                "jsessionid_enc": row.jsessionid_enc,
                "updated_at": row.updated_at,
            }

    async def delete_linkedin_session(self, user_id: str) -> bool:
        async with self._session() as session:
            result = await session.execute(
                delete(LinkedInSession).where(LinkedInSession.user_id == user_id)
            )
            await session.commit()
            return result.rowcount > 0


# Global database instance
db = Database()
