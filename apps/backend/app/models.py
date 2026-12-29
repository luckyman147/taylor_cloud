"""SQLAlchemy ORM models for Resume Matcher.

A single declarative ``Base`` backs all tables (doc tables migrated from
TinyDB plus the new ``applications`` and ``api_keys`` tables). The facade in
``app/database.py`` converts ORM rows to plain dicts so the rest of the app
never sees ORM objects — preserving the TinyDB-era contracts.
"""

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow_iso() -> str:
    """Return the current UTC time as an ISO-8601 string.

    Timestamps are stored as strings (not native datetimes) to preserve the
    TinyDB-era behavior: code compares them lexically and returns them to
    clients verbatim.
    """
    return datetime.now(timezone.utc).isoformat()


def _current_user_id() -> str | None:
    """Owner stamp for new rows: the request's ContextVar identity (plan §6.2).

    Lazy import keeps ``models`` free of app-import cycles. Returns None
    outside a request (lifespan backfill/seed paths stamp explicitly) — the
    scoping layer ignores that identity entirely.
    """
    from app.auth.context import get_user_id

    return get_user_id()


class Base(DeclarativeBase):
    """Declarative base shared by every table."""


class Resume(Base):
    """A resume document (master or tailored)."""

    __tablename__ = "resumes"

    resume_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    content: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(String, default="md")
    filename: Mapped[str | None] = mapped_column(String, nullable=True)
    is_master: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_id: Mapped[str | None] = mapped_column(String, nullable=True)
    processed_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    processing_status: Mapped[str] = mapped_column(String, default="pending")
    embedding: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_letter: Mapped[str | None] = mapped_column(Text, nullable=True)
    outreach_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    interview_prep: Mapped[str | None] = mapped_column(Text, nullable=True)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    # Dynamic per-resume fields (e.g. ``template_settings``) live here; the
    # facade flattens the map to top-level keys on read, mirroring ``Job``.
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # original_markdown has *absence* semantics in the TinyDB era: the key was
    # omitted entirely when None. The facade reproduces that by only emitting
    # the key when this column is non-null.
    original_markdown: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class Job(Base):
    """A job description.

    Only the stable columns are first-class; everything the pipeline attaches
    dynamically (``job_keywords``, ``job_keywords_hash``, ``preview_hash``,
    ``preview_hashes``, ``preview_prompt_id``, ``company``, ``role``) lives in
    ``metadata_json``. The facade flattens that map to top-level keys on read
    and merges non-core keys into it on update, reproducing TinyDB semantics.
    """

    __tablename__ = "jobs"

    job_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    content: Mapped[str] = mapped_column(Text)
    resume_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class Improvement(Base):
    """A tailoring result linking an original resume, a tailored resume, and a job."""

    __tablename__ = "improvements"

    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    original_resume_id: Mapped[str] = mapped_column(String)
    tailored_resume_id: Mapped[str] = mapped_column(String, index=True)
    job_id: Mapped[str] = mapped_column(String)
    improvements: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class Application(Base):
    """A Kanban application-tracker card."""

    __tablename__ = "applications"
    __table_args__ = (
        # Concurrency-safe dedupe: a card is unique per (job, applied resume).
        # The app-level select-then-insert relies on this to collapse races.
        UniqueConstraint("job_id", "resume_id", name="uq_application_job_resume"),
    )

    application_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    job_id: Mapped[str] = mapped_column(String, index=True)
    # The applied/tailored resume shown in the modal and opened by "Edit".
    resume_id: Mapped[str] = mapped_column(String, index=True)
    # Optional base resume the tailored one descends from (powers "stack" grouping).
    master_resume_id: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="applied", index=True)
    company: Mapped[str | None] = mapped_column(String, nullable=True)
    role: Mapped[str | None] = mapped_column(String, nullable=True)
    applied_at: Mapped[str | None] = mapped_column(String, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Rejection-learning fields (opt-in, powers career insights).
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    interview_rounds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class Company(Base):
    """A tracked company the user applies to.

    ``company_size`` / ``company_type`` store stable enum keys (decoupled from
    i18n labels); ``email`` / ``website`` / ``linkedin_url`` are stored as
    plain strings. ``name`` is unique (case-insensitively enforced by the
    facade) so a company can't be created twice.
    """

    __tablename__ = "companies"
    __table_args__ = (
        # Case-insensitive dedupe stays facade-side; the DB rule is per-user (plan §5.3).
        UniqueConstraint("user_id", "name", name="uq_companies_user_name"),
    )

    company_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    name: Mapped[str] = mapped_column(String, index=True)
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    phone: Mapped[str | None] = mapped_column(String, nullable=True)
    address: Mapped[str | None] = mapped_column(String, nullable=True)
    city: Mapped[str | None] = mapped_column(String, nullable=True)
    country: Mapped[str | None] = mapped_column(String, nullable=True)
    website: Mapped[str | None] = mapped_column(String, nullable=True)
    company_size: Mapped[str | None] = mapped_column(String, nullable=True)
    company_type: Mapped[str | None] = mapped_column(String, nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String, nullable=True)
    industry: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    year_founded: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class SentEmail(Base):
    """A historical record of an outreach email sent to a company.

    Stores the message snapshot (subject/body/recipient/attachments metadata)
    so the user can review what was sent. Attachments are not stored as
    binaries — only name/type/size metadata.
    """

    __tablename__ = "sent_emails"

    log_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    company_id: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    company_name: Mapped[str] = mapped_column(String, default="")
    recipient_email: Mapped[str] = mapped_column(String)
    subject: Mapped[str] = mapped_column(String)
    body: Mapped[str] = mapped_column(Text)
    attachments_json: Mapped[str] = mapped_column(Text, default="[]")
    sent_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class ChatThread(Base):
    """A persistent chat conversation thread.

    ``mode`` stores the base mode (ask, agent, search).
    ``skills`` stores active skill IDs as JSON array (coach, recruiter, resume_analyst).
    ``title`` is auto-generated from the first user message and can be renamed.
    """

    __tablename__ = "chat_threads"

    thread_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    title: Mapped[str] = mapped_column(String, default="New Chat")
    mode: Mapped[str] = mapped_column(String, default="ask")
    skills: Mapped[str] = mapped_column(String, default="[]")
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class ChatMessage(Base):
    """A single message in a chat thread.

    ``envelope_json`` stores the structured payload (cards, actions, stats,
    pending_action, memory_candidates, followups, sources) for assistant
    messages; null for user messages.
    """

    __tablename__ = "chat_messages"

    message_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    thread_id: Mapped[str] = mapped_column(String, index=True)
    role: Mapped[str] = mapped_column(String)  # "user" | "assistant"
    content: Mapped[str] = mapped_column(Text)
    envelope_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    parent_message_id: Mapped[str | None] = mapped_column(String, nullable=True, default=None)
    version: Mapped[int] = mapped_column(default=1)
    superseded: Mapped[bool] = mapped_column(default=False)
    stream_events_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class ChatMemory(Base):
    """A durable career preference extracted from a chat conversation.

    Active memories are injected into the planner prompt so future turns
    remember the user's stated preferences. Dismissed memories are kept
    for deduplication but not shown.
    """

    __tablename__ = "chat_memories"
    __table_args__ = (
        # Was globally unique (leaks/collides across users) — per-user now (plan §5.3).
        UniqueConstraint("user_id", "statement", name="uq_chat_memories_user_statement"),
    )

    memory_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    statement: Mapped[str] = mapped_column(String, index=True)
    source_thread_id: Mapped[str | None] = mapped_column(String, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    embedding: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class PracticeSession(Base):
    """A recorded interview-practice session (answer + AI feedback).

    Stores the scenario snapshot, the user's spoken/written answer, and the
    AI feedback (score, level, strengths, improvements, recommended points,
    follow-ups) so practice history can be reviewed later. ``scenario_id`` is
    None for ad-hoc sessions started from the "Have an idea?" custom input.
    """

    __tablename__ = "practice_sessions"

    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    scenario_id: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    scenario_title: Mapped[str] = mapped_column(String)
    scenario_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    answer: Mapped[str] = mapped_column(Text)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    level: Mapped[str | None] = mapped_column(String, nullable=True)
    feedback_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class Contact(Base):
    """A tracked networking contact.

    ``goal`` / ``status`` / ``relationship`` store stable enum keys (decoupled
    from i18n labels). ``name`` is unique (case-insensitively enforced by the
    facade) so a contact can't be created twice.
    """

    __tablename__ = "contacts"
    __table_args__ = (
        # Case-insensitive dedupe stays facade-side; the DB rule is per-user (plan §5.3).
        UniqueConstraint("user_id", "name", name="uq_contacts_user_name"),
    )

    contact_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    name: Mapped[str] = mapped_column(String, index=True)
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    company: Mapped[str | None] = mapped_column(String, nullable=True)
    location: Mapped[str | None] = mapped_column(String, nullable=True)
    goal: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str | None] = mapped_column(String, nullable=True)
    relationship: Mapped[str | None] = mapped_column(String, nullable=True)
    follow_up_date: Mapped[str | None] = mapped_column(String, nullable=True)
    description: Mapped[str | None] = mapped_column(String, nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String, nullable=True)
    website_url: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class ApiKey(Base):
    """An encrypted LLM provider API key.

    ``provider`` is the *key-store* provider name (e.g. ``google`` for the
    ``gemini`` LLM provider, via ``_PROVIDER_KEY_MAP``). Only ciphertext is
    stored; plaintext exists in memory only at call time.
    """

    __tablename__ = "api_keys"

    # Composite PK (plan §5.3): one row per (user, provider). NOT NULL is
    # load-bearing — the PK swap in db_engine backfills legacy rows first.
    user_id: Mapped[str] = mapped_column(
        String,
        primary_key=True,
        default=lambda: _current_user_id() or "local",
    )
    provider: Mapped[str] = mapped_column(String, primary_key=True)
    ciphertext: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class CareerProfile(Base):
    """The user's single-row career profile (My Profile page).

    ``career_goals`` / ``target_roles`` / ``target_locations`` store JSON lists
    of free-text strings. Personal info is seeded from the master resume's
    ``personalInfo`` but is editable here independently.
    """

    __tablename__ = "career_profiles"
    __table_args__ = (
        # One profile per user (plan §5.3) — was implicitly global single-user.
        UniqueConstraint("user_id", name="uq_career_profiles_user"),
    )

    profile_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    title: Mapped[str | None] = mapped_column(String, nullable=True)
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    phone: Mapped[str | None] = mapped_column(String, nullable=True)
    location: Mapped[str | None] = mapped_column(String, nullable=True)
    website: Mapped[str | None] = mapped_column(String, nullable=True)
    linkedin: Mapped[str | None] = mapped_column(String, nullable=True)
    github: Mapped[str | None] = mapped_column(String, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    career_goals: Mapped[list] = mapped_column(JSONB, default=list)
    target_roles: Mapped[list] = mapped_column(JSONB, default=list)
    target_locations: Mapped[list] = mapped_column(JSONB, default=list)
    target_salary_min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_salary_max: Mapped[int | None] = mapped_column(Integer, nullable=True)
    work_experience: Mapped[list] = mapped_column(JSONB, default=list)
    languages: Mapped[list] = mapped_column(JSONB, default=list)
    awards: Mapped[list] = mapped_column(JSONB, default=list)
    source_resume_id: Mapped[str | None] = mapped_column(String, nullable=True)
    source_resume_title: Mapped[str | None] = mapped_column(String, nullable=True)
    avatar: Mapped[str | None] = mapped_column(String, nullable=True)
    email_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class CareerSkill(Base):
    """A skill on the user's career profile.

    ``proficiency`` is 1-5; ``last_used`` is a "YYYY" or "YYYY-MM" string.
    ``name`` is unique (case-insensitively enforced by the facade) so a skill
    can't be added twice.
    """

    __tablename__ = "career_skills"
    __table_args__ = (
        # Was globally unique (leaks/collides across users) — per-user now (plan §5.3).
        UniqueConstraint("user_id", "name", name="uq_career_skills_user_name"),
    )

    skill_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    name: Mapped[str] = mapped_column(String, index=True)
    category: Mapped[str | None] = mapped_column(String, nullable=True)
    proficiency: Mapped[int | None] = mapped_column(Integer, nullable=True)
    years_experience: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_used: Mapped[str | None] = mapped_column(String, nullable=True)
    embedding: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class CareerCertification(Base):
    """A certification listed on the user's career profile."""

    __tablename__ = "career_certifications"

    certification_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    name: Mapped[str] = mapped_column(String)
    issuer: Mapped[str | None] = mapped_column(String, nullable=True)
    date_obtained: Mapped[str | None] = mapped_column(String, nullable=True)
    url: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class CareerEducation(Base):
    """An education entry on the user's career graph."""

    __tablename__ = "career_education"

    education_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    institution: Mapped[str] = mapped_column(String)
    degree: Mapped[str | None] = mapped_column(String, nullable=True)
    years: Mapped[str | None] = mapped_column(String, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class CareerProject(Base):
    """A personal project node on the user's career graph.

    ``languages`` and ``readme`` are populated when a project is imported
    from GitHub (repo languages + README snapshot) and survive edits to the
    core fields.
    """

    __tablename__ = "career_projects"

    project_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    name: Mapped[str] = mapped_column(String)
    role: Mapped[str | None] = mapped_column(String, nullable=True)
    years: Mapped[str | None] = mapped_column(String, nullable=True)
    github: Mapped[str | None] = mapped_column(String, nullable=True)
    website: Mapped[str | None] = mapped_column(String, nullable=True)
    description: Mapped[list] = mapped_column(JSONB, default=list)
    languages: Mapped[list] = mapped_column(JSONB, default=list)
    readme: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String, default="completed")
    attachments: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class CareerAchievement(Base):
    """An achievement / award node on the user's career graph."""

    __tablename__ = "career_achievements"

    achievement_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    title: Mapped[str] = mapped_column(String)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    date: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class CareerEntrySkill(Base):
    """A skill linked to a graph entry (work experience or project).

    ``entry_type`` is ``"experience"`` (``entry_key`` = index into the
    profile's ``work_experience`` list) or ``"project"`` (``entry_key`` =
    the project's stable ``project_id``). Edges for experience indices are
    pruned whenever the work-experience list is rewritten, so a deleted row
    never leaves an orphan edge pointing at a shifted index.
    """

    __tablename__ = "career_entry_skills"
    __table_args__ = (
        # user_id prefix is load-bearing: entry_key is an experience *index*
        # (0,1,2…) for experience edges, so two users' index-0 skills would
        # collide under the old global rule (added with Phase 3 scoping).
        UniqueConstraint(
            "user_id", "entry_type", "entry_key", "skill_name", name="uq_career_entry_skill"
        ),
    )

    entry_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    entry_type: Mapped[str] = mapped_column(String)
    entry_key: Mapped[str] = mapped_column(String)
    skill_name: Mapped[str] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class SkillResource(Base):
    """Cached learning resources for a skill (UI-only, not in career memory).

    ``resources`` is a JSON list of ``{title, url, source}`` — LLM-proposed
    and server-side verified before caching (see ``services/link_verifier``).
    Deliberately excluded from ``career_data_fingerprint``: refreshing links
    must not bust the chat-memory cache, and the bundle never reads it.
    """

    __tablename__ = "skill_resources"
    __table_args__ = (
        # Was globally unique (leaks/collides across users) — per-user now (plan §5.3).
        UniqueConstraint("user_id", "skill", name="uq_skill_resources_user_skill"),
    )

    skill_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    skill: Mapped[str] = mapped_column(String, index=True)
    resources: Mapped[list] = mapped_column(JSONB, default=list)
    retrieved_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class ScrapedJob(Base):
    """A scraped job listing saved as a draft."""

    __tablename__ = "scraped_jobs"

    job_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    search_id: Mapped[str] = mapped_column(String, index=True)
    resume_id: Mapped[str] = mapped_column(String, index=True)
    title: Mapped[str] = mapped_column(String)
    company: Mapped[str] = mapped_column(String, default="")
    location: Mapped[str] = mapped_column(String, default="")
    url: Mapped[str] = mapped_column(String, default="")
    source: Mapped[str] = mapped_column(String, default="")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_date: Mapped[str | None] = mapped_column(String, nullable=True)
    relevance_score: Mapped[float] = mapped_column(default=0.0)
    remote: Mapped[bool] = mapped_column(Boolean, default=False)
    easy_apply: Mapped[bool] = mapped_column(Boolean, default=False)
    job_type: Mapped[str | None] = mapped_column(String, nullable=True)
    experience_level: Mapped[str | None] = mapped_column(String, nullable=True)
    salary: Mapped[str | None] = mapped_column(String, nullable=True)
    languages: Mapped[list] = mapped_column(JSONB, default=list)
    applied: Mapped[bool] = mapped_column(Boolean, default=False)
    applied_resume_id: Mapped[str | None] = mapped_column(String, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    embedding: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class MCPServer(Base):
    """A registered MCP server (user-added custom).

    Stores server metadata, connection info, cached tool list, and health
    tracking. Credentials are stored separately in MCPCredential (encrypted).
    """

    __tablename__ = "mcp_servers"

    server_id: Mapped[str] = mapped_column(String, primary_key=True)
    # Legacy rows predate multi-user (NULL until the §5.5 backfill stamps them);
    # new rows default from the ContextVar like every other data table (§6.2).
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    name: Mapped[str] = mapped_column(String, index=True)
    display_name: Mapped[str | None] = mapped_column(String, nullable=True)
    url: Mapped[str | None] = mapped_column(String, nullable=True)
    transport: Mapped[str] = mapped_column(String, default="streamable-http")
    server_kind: Mapped[str] = mapped_column(String, default="remote")  # remote | local_stdio | managed
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String, default="unverified")  # unverified | connected | error | needs_configuration
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    tools_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # DEPRECATED: cached tool list, use MCPTool table
    last_connected_at: Mapped[str | None] = mapped_column(String, nullable=True)
    # Health tracking
    health_last_success: Mapped[str | None] = mapped_column(String, nullable=True)
    health_last_failure: Mapped[str | None] = mapped_column(String, nullable=True)
    health_consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    health_avg_latency_ms: Mapped[float] = mapped_column(default=0.0)
    health_total_calls: Mapped[int] = mapped_column(Integer, default=0)
    health_success_calls: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class MCPCredential(Base):
    """An encrypted credential for an MCP server.

    Stores API keys, bearer tokens, OAuth tokens, etc. encrypted via Fernet.
    The LLM never sees these -- they are injected at the HTTP transport layer.
    """

    __tablename__ = "mcp_credentials"

    credential_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    server_id: Mapped[str] = mapped_column(String, index=True)
    auth_type: Mapped[str] = mapped_column(String)  # none | api_key | bearer | basic | custom_headers | oauth
    auth_config: Mapped[str] = mapped_column(Text)  # DEPRECATED: encrypted JSON, kept for migration
    # Per-type encrypted fields
    api_key_header_name: Mapped[str | None] = mapped_column(String, nullable=True)
    encrypted_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_username: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_password: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_custom_headers: Mapped[str | None] = mapped_column(Text, nullable=True)  # encrypted JSON: {key: value}
    # OAuth fields
    oauth_authorization_url: Mapped[str | None] = mapped_column(String, nullable=True)
    oauth_token_url: Mapped[str | None] = mapped_column(String, nullable=True)
    oauth_client_id: Mapped[str | None] = mapped_column(String, nullable=True)
    encrypted_client_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    oauth_scope: Mapped[str | None] = mapped_column(String, nullable=True)
    token_expiry: Mapped[str | None] = mapped_column(String, nullable=True)
    oauth_state_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    oauth_state_expires_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class ToolUsageStats(Base):
    """Historical usage stats for a tool (built-in or MCP).

    Tracks success rate, latency, and last error to power the tool ranker
    and reliability-based ranking.
    """

    __tablename__ = "tool_usage_stats"

    tool_name: Mapped[str] = mapped_column(String, primary_key=True)
    total_calls: Mapped[int] = mapped_column(Integer, default=0)
    successful_calls: Mapped[int] = mapped_column(Integer, default=0)
    avg_latency_ms: Mapped[float] = mapped_column(default=0.0)
    last_used_at: Mapped[str | None] = mapped_column(String, nullable=True)
    last_error_at: Mapped[str | None] = mapped_column(String, nullable=True)
    last_error_type: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class MCPTool(Base):
    """A discovered tool from an MCP server.

    Tracks tool metadata, enable/disable state, and ownership by server.
    """

    __tablename__ = "mcp_tools"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    server_id: Mapped[str] = mapped_column(String, index=True)
    name: Mapped[str] = mapped_column(String)  # original tool name (e.g., "search_jobs")
    public_name: Mapped[str] = mapped_column(String)  # namespaced (e.g., "my_server__search_jobs")
    description: Mapped[str] = mapped_column(Text, default="")
    input_schema: Mapped[str] = mapped_column(Text, default="{}")  # JSON string
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_discovered_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class ChatEvaluation(Base):
    """Evaluation scores for a chat response (DeepEval metrics)."""

    __tablename__ = "chat_evaluations"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    thread_id: Mapped[str] = mapped_column(String, index=True)
    message_id: Mapped[str | None] = mapped_column(String, nullable=True)
    input_text: Mapped[str] = mapped_column(Text)
    output_text: Mapped[str] = mapped_column(Text)
    context: Mapped[str | None] = mapped_column(Text, nullable=True)
    relevancy_score: Mapped[float | None] = mapped_column(default=None)
    faithfulness_score: Mapped[float | None] = mapped_column(default=None)
    hallucination_score: Mapped[float | None] = mapped_column(default=None)
    bias_score: Mapped[float | None] = mapped_column(default=None)
    coherence_score: Mapped[float | None] = mapped_column(default=None)
    overall_score: Mapped[float | None] = mapped_column(default=None)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)

class PendingAction(Base):
    """A tool action awaiting user confirmation."""
    __tablename__ = "pending_actions"

    token: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    thread_id: Mapped[str] = mapped_column(String, index=True)
    tool: Mapped[str] = mapped_column(String)
    args_json: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="pending")
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    expires_at: Mapped[str] = mapped_column(String)


# ---------------------------------------------------------------------------
# Multi-user identity (docs/plans/2026-10-03-multi-user-auth.md §5.1)
# ---------------------------------------------------------------------------


def _uuid4_hex() -> str:
    """Random 32-char hex PK (uuid4 without dashes)."""
    import uuid

    return uuid.uuid4().hex


class User(Base):
    """An account. ``password_hash`` NULL ⇒ OAuth-only account."""

    __tablename__ = "users"

    user_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid4_hex)
    # Casefolded at write time by the auth facade; UNIQUE enforced by index.
    email: Mapped[str] = mapped_column(String, unique=True, index=True)
    username: Mapped[str] = mapped_column(String, unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    role: Mapped[str] = mapped_column(String, default="member")  # owner | admin | member
    status: Mapped[str] = mapped_column(String, default="active")  # active | locked | disabled
    totp_secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[str | None] = mapped_column(String, nullable=True)
    email_verified_at: Mapped[str | None] = mapped_column(String, nullable=True)
    # Profile/onboarding finished (server-durable successor of the localStorage
    # onboarding flags): set by POST /auth/onboarding/complete, backfilled to
    # true for accounts that already own a resume.
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    # GitHub connection — per-user secret field (plan §7); replaces the legacy
    # plaintext data/github_token.json (folded into the owner at first
    # auth-enabled boot). Encrypted with the owner's DEK.
    github_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    github_login: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    last_login_at: Mapped[str | None] = mapped_column(String, nullable=True)


class Identity(Base):
    """Federated identity (e.g. Google) linked to a user."""

    __tablename__ = "identities"
    __table_args__ = (UniqueConstraint("provider", "provider_subject", name="uq_identity_provider_subject"),)

    identity_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid4_hex)
    user_id: Mapped[str] = mapped_column(String, index=True)
    provider: Mapped[str] = mapped_column(String)  # google | github | ...
    provider_subject: Mapped[str] = mapped_column(String)
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class UserSession(Base):
    """A browser session. ``access_token_hash`` is the SHA-256 of the
    current access cookie (an HS256 JWT); ``prev_access_token_hash`` keeps
    the token rotation replaced (honored only inside the grace window).
    ``two_fa_passed=0`` marks a partial (password-only) session restricted
    to the 2FA endpoints."""

    __tablename__ = "sessions"

    session_id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid4_hex)
    user_id: Mapped[str] = mapped_column(String, index=True)
    access_token_hash: Mapped[str] = mapped_column(String, unique=True, index=True)
    prev_access_token_hash: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    access_rotated_at: Mapped[str | None] = mapped_column(String, nullable=True)
    family_id: Mapped[str] = mapped_column(String, index=True)
    two_fa_passed: Mapped[bool] = mapped_column(Boolean, default=True)
    issued_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    expires_at: Mapped[str] = mapped_column(String)
    revoked_at: Mapped[str | None] = mapped_column(String, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String, nullable=True)
    ip: Mapped[str | None] = mapped_column(String, nullable=True)


class RefreshToken(Base):
    """One row per issued refresh token. ``token_hash`` is the SHA-256 of
    the cookie value; ``used_at`` marks rotation. Claimed atomically."""

    __tablename__ = "refresh_tokens"

    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, index=True)
    family_id: Mapped[str] = mapped_column(String, index=True)
    user_id: Mapped[str] = mapped_column(String, index=True)
    expires_at: Mapped[str] = mapped_column(String)
    used_at: Mapped[str | None] = mapped_column(String, nullable=True)
    replaced_by: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class RecoveryCode(Base):
    """Single-use 2FA recovery code (SHA-256 of normalized code at rest)."""

    __tablename__ = "recovery_codes"
    __table_args__ = (UniqueConstraint("code_hash", name="uq_recovery_code_hash"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid4_hex)
    user_id: Mapped[str] = mapped_column(String, index=True)
    code_hash: Mapped[str] = mapped_column(String)
    used_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class AuthState(Base):
    """Single-use OAuth state row shared by Google login and MCP OAuth.

    Usage state lives here (never in the token itself) so replays are
    detectable: claim via conditional UPDATE on ``used_at``."""

    __tablename__ = "auth_state"

    state_hash: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String)  # google_login | github_login | mcp_oauth
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    server_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    payload_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # Fernet: PKCE verifier, etc.
    expires_at: Mapped[str] = mapped_column(String)
    used_at: Mapped[str | None] = mapped_column(String, nullable=True)
    revoked_at: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class AuthEvent(Base):
    """Security audit trail (login, lockout, reuse, 2FA, ...)."""

    __tablename__ = "auth_events"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid4_hex)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    event: Mapped[str] = mapped_column(String, index=True)
    ip: Mapped[str | None] = mapped_column(String, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso, index=True)


class UserKey(Base):
    """Per-user data key: DEK wrapped by the master KEK (data/.secret_key)."""

    __tablename__ = "user_keys"

    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    wrapped_dek: Mapped[str] = mapped_column(Text)
    kek_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    rotated_at: Mapped[str | None] = mapped_column(String, nullable=True)


class UserSetting(Base):
    """Per-user settings JSON (LLM provider/model, flags, languages, SMTP)."""

    __tablename__ = "user_settings"

    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    settings_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class EmailAccount(Base):
    """A configured sender email account (Microsoft Outlook, Gmail, or custom SMTP)."""

    __tablename__ = "email_accounts"

    account_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True, default=_current_user_id)
    provider: Mapped[str] = mapped_column(String, default="smtp")  # smtp | outlook | gmail
    email: Mapped[str] = mapped_column(String, index=True)
    display_name: Mapped[str] = mapped_column(String, default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    smtp_host: Mapped[str | None] = mapped_column(String, nullable=True)
    smtp_port: Mapped[int] = mapped_column(Integer, default=587)
    use_tls: Mapped[bool] = mapped_column(Boolean, default=True)
    encrypted_password: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expiry: Mapped[str | None] = mapped_column(String, nullable=True)
    oauth_client_id: Mapped[str | None] = mapped_column(String, nullable=True)
    encrypted_client_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)


class LinkedInSession(Base):
    """Per-user LinkedIn cookies for the linkedin-mcp supervisor.

    ``li_at_enc``/``jsessionid_enc`` are Fernet ciphertexts under the
    caller's DEK (``encrypt_for_user``); plaintext never touches the DB.
    """

    __tablename__ = "linkedin_sessions"

    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    li_at_enc: Mapped[str] = mapped_column(Text)
    jsessionid_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(String, default=_utcnow_iso)

