"""Phase 3 exit criteria: data scoping, stamping, and cross-user isolation.

Part 1 (§5.5 backfill): ``stamp_user_rows`` claims legacy NULL/'local' rows
and flat upload dirs for their owner. Part 2 (plan §6/§10.3): two
authenticated users never see each other's rows — zero cross-reads/writes,
per-user unique constraints, one master resume per user, scoped
stats/fingerprint/reset, api-keys and RAG and MCP state and career caches
all keyed to the caller.
"""

from pathlib import Path

from sqlalchemy import select

from app.models import ApiKey, CareerSkill, Company, Resume


async def _add_legacy_company(db, name: str, company_id: str) -> None:
    """Insert a pre-multi-user row (no ContextVar in tests → user_id NULL)."""
    async with db._session() as session:
        session.add(Company(company_id=company_id, name=name))
        await session.commit()


async def _company_owner(db, name: str) -> str | None:
    async with db._session() as session:
        row = (
            await session.execute(select(Company).where(Company.name == name))
        ).scalar_one_or_none()
        return row.user_id if row else None


async def _api_key_owner(db, provider: str) -> str | None:
    async with db._session() as session:
        row = (
            await session.execute(select(ApiKey).where(ApiKey.provider == provider))
        ).scalar_one_or_none()
        return row.user_id if row else None


class TestStampUserRows:
    async def test_single_user_claims_legacy_rows_and_uploads(
        self, isolated_db, auth_env, monkeypatch, tmp_path: Path
    ):
        from app.auth.backfill import ensure_owner_user, stamp_user_rows
        from app.config import settings

        monkeypatch.setattr(settings, "data_dir", tmp_path)

        # Legacy pre-multi-user state: NULL company row, 'local' api key,
        # flat upload dirs.
        await _add_legacy_company(isolated_db, "Legacy Co", "cmp_legacy")
        isolated_db.set_api_key_ciphertext("openai", "enc-blob")
        avatars = tmp_path / "uploads" / "avatars"
        avatars.mkdir(parents=True)
        (avatars / "legacy.jpg").write_bytes(b"img")
        projects = tmp_path / "uploads" / "projects" / "prj1"
        projects.mkdir(parents=True)
        (projects / "file.png").write_bytes(b"png")

        owner = await ensure_owner_user()
        assert owner is not None
        await stamp_user_rows()

        assert await _company_owner(isolated_db, "Legacy Co") == owner["user_id"]
        assert await _api_key_owner(isolated_db, "openai") == owner["user_id"]
        assert not avatars.exists()  # moved whole dir into the owner's layout
        assert not projects.exists()
        moved = tmp_path / "uploads" / owner["user_id"]
        assert (moved / "avatars" / "legacy.jpg").read_bytes() == b"img"
        assert (moved / "projects" / "prj1" / "file.png").read_bytes() == b"png"

        # Idempotent: a second run finds nothing to move or stamp.
        await stamp_user_rows()
        assert await _company_owner(isolated_db, "Legacy Co") == owner["user_id"]

    async def test_multi_user_stamps_local_to_owner_and_skips_null(
        self, isolated_db, auth_env, monkeypatch, tmp_path: Path
    ):
        from app.auth.backfill import ensure_owner_user, stamp_user_rows
        from app.config import settings

        monkeypatch.setattr(settings, "data_dir", tmp_path)

        owner = await ensure_owner_user()
        assert owner is not None
        await isolated_db.create_user(
            email="second@example.com",
            username="second",
            password_hash="x",
            role="member",
        )

        await _add_legacy_company(isolated_db, "Ambiguous Co", "cmp_ambiguous")
        isolated_db.set_api_key_ciphertext("anthropic", "enc-blob")
        await stamp_user_rows()

        # 'local' api_keys rows are the unambiguous pre-auth single-user data.
        assert await _api_key_owner(isolated_db, "anthropic") == owner["user_id"]
        # NULL rows are ambiguous with 2 users — left untouched, only warned.
        assert await _company_owner(isolated_db, "Ambiguous Co") is None

    async def test_auth_disabled_is_a_noop(self, isolated_db, tmp_path: Path):
        from app.auth.backfill import stamp_user_rows
        from app.config import settings

        assert settings.auth_enabled is False
        await _add_legacy_company(isolated_db, "Untouched Co", "cmp_off")
        await stamp_user_rows()
        assert await _company_owner(isolated_db, "Untouched Co") is None


# ---------------------------------------------------------------------------
# Part 2 — two users, zero cross-reads/writes (plan §10.3)
# ---------------------------------------------------------------------------

PASSWORD = "correct horse battery 12"


async def _client():
    """Fresh ASGI client with its own cookie jar (= its own session)."""
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _signup(client, email: str, username: str) -> dict:
    """Register and return the user dict (cookies stay in ``client``)."""
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "username": username, "password": PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["user"]


async def _seed_company(db, company_id: str, name: str, uid: str) -> None:
    async with db._session() as session:
        session.add(Company(company_id=company_id, name=name, user_id=uid))
        await session.commit()


async def _company_row_owner(db, company_id: str) -> str | None:
    async with db._session() as session:
        row = (
            await session.execute(select(Company).where(Company.company_id == company_id))
        ).scalar_one_or_none()
        return row.user_id if row else None


async def _seed_resume(db, resume_id: str, uid: str, *, master: bool = False) -> None:
    async with db._session() as session:
        session.add(
            Resume(
                resume_id=resume_id,
                user_id=uid,
                content=f"# {resume_id}",
                is_master=master,
                processing_status="ready",
            )
        )
        await session.commit()


async def _resume_exists(db, resume_id: str) -> bool:
    """Unscoped existence probe (no ContextVar in tests → global view)."""
    async with db._session() as session:
        return await session.get(Resume, resume_id) is not None


async def _company_names(client) -> set[str]:
    resp = await client.get("/api/v1/companies")
    assert resp.status_code == 200, resp.text
    return {c["name"] for c in resp.json()["companies"]}


class TestCrossUserReadsWrites:
    async def test_companies_are_disjoint_and_cross_access_404s(
        self, isolated_db, auth_env, auth_client
    ):
        owner = await _signup(auth_client, "alice@example.com", "alice")
        async with await _client() as client_b:
            member = await _signup(client_b, "bob@example.com", "bob")

            await _seed_company(isolated_db, "cmp_a", "Alpha Corp", owner["user_id"])
            await _seed_company(isolated_db, "cmp_b", "Beta Corp", member["user_id"])

            assert await _company_names(auth_client) == {"Alpha Corp"}
            assert await _company_names(client_b) == {"Beta Corp"}

            # Cross-read / cross-write: every path404s on the other user's id.
            assert (
                await auth_client.get("/api/v1/companies/cmp_b")
            ).status_code == 404
            assert (
                await auth_client.patch(
                    "/api/v1/companies/cmp_b", json={"name": "Pwned"}
                )
            ).status_code == 404
            assert (
                await auth_client.delete("/api/v1/companies/cmp_b")
            ).status_code == 404

            # The failed writes must not have touched B's row.
            assert await _company_row_owner(isolated_db, "cmp_b") == member["user_id"]
            assert await _company_names(client_b) == {"Beta Corp"}

            # Case-insensitive dedupe is per-user: A may own a name that
            # differs only by case from B's row (a global dedupe would409).
            created = await auth_client.post(
                "/api/v1/companies", json={"name": "beta corp"}
            )
            assert created.status_code == 201, created.text
            created_id = created.json()["company_id"]
            assert await _company_row_owner(isolated_db, created_id) == owner["user_id"]

            # B's view still contains exactly B's data.
            assert await _company_names(client_b) == {"Beta Corp"}
            assert await _company_names(auth_client) == {"Alpha Corp", "beta corp"}

    async def test_skills_uniques_are_per_user_not_global(
        self, isolated_db, auth_env, auth_client
    ):
        await _signup(auth_client, "alice@example.com", "alice")
        async with await _client() as client_b:
            await _signup(client_b, "bob@example.com", "bob")

            # Same name across users: allowed — UNIQUE(user_id, name).
            first = await auth_client.post(
                "/api/v1/profile/skills", json={"name": "Python"}
            )
            assert first.status_code == 201, first.text
            cross = await client_b.post(
                "/api/v1/profile/skills", json={"name": "python"}
            )
            assert cross.status_code == 201, cross.text

            # Same name within one user: still deduped (case-insensitive).
            dup = await auth_client.post(
                "/api/v1/profile/skills", json={"name": "PYTHON"}
            )
            assert dup.status_code == 409

            # And each bundle lists exactly its owner's skill.
            mem_a = await auth_client.get("/api/v1/profile/memory")
            mem_b = await client_b.get("/api/v1/profile/memory")
            names_a = {s["name"] for s in mem_a.json()["skills"]}
            names_b = {s["name"] for s in mem_b.json()["skills"]}
            assert names_a == {"Python"}
            assert names_b == {"python"}

    async def test_each_user_keeps_their_own_master_resume(
        self, isolated_db, auth_env, auth_client
    ):
        owner = await _signup(auth_client, "alice@example.com", "alice")
        async with await _client() as client_b:
            member = await _signup(client_b, "bob@example.com", "bob")

            # Multi-master model: one master per user, both coexist.
            await _seed_resume(
                isolated_db, "ra_master", owner["user_id"], master=True
            )
            await _seed_resume(
                isolated_db, "ra_tailored", owner["user_id"], master=False
            )
            await _seed_resume(
                isolated_db, "rb_master", member["user_id"], master=True
            )
            async with isolated_db._session() as session:
                masters = (
                    (await session.execute(select(Resume).where(Resume.is_master.is_(True))))
                    .scalars()
                    .all()
                )
            assert {m.resume_id for m in masters} == {"ra_master", "rb_master"}

            list_a = await auth_client.get(
                "/api/v1/resumes/list", params={"include_master": True}
            )
            list_b = await client_b.get(
                "/api/v1/resumes/list", params={"include_master": True}
            )
            ids_a = {r["resume_id"] for r in list_a.json()["data"]}
            ids_b = {r["resume_id"] for r in list_b.json()["data"]}
            assert ids_a == {"ra_master", "ra_tailored"}
            assert ids_b == {"rb_master"}

            # Cross-fetch is a 404, own fetch is a 200.
            assert (
                await auth_client.get(
                    "/api/v1/resumes", params={"resume_id": "rb_master"}
                )
            ).status_code == 404
            assert (
                await auth_client.get(
                    "/api/v1/resumes", params={"resume_id": "ra_master"}
                )
            ).status_code == 200


class TestStatsFingerprintResetScoped:
    async def test_fingerprint_reflects_only_the_callers_rows(
        self, isolated_db, auth_env
    ):
        from app.auth.context import clear_current_user, set_current_user

        uid_a, uid_b = "fp-a", "fp-b"
        await _seed_resume(isolated_db, "fp_ra", uid_a, master=True)
        await _seed_resume(isolated_db, "fp_ra2", uid_a, master=False)
        async with isolated_db._session() as session:
            session.add(CareerSkill(skill_id="fp_sk_a", name="Alpha", user_id=uid_a))
            session.add(CareerSkill(skill_id="fp_sk_b", name="Beta", user_id=uid_b))
            await session.commit()

        try:
            set_current_user({"user_id": uid_a})
            fp_a1 = await isolated_db.career_data_fingerprint()
            set_current_user({"user_id": uid_b})
            fp_b1 = await isolated_db.career_data_fingerprint()
            # Unscoped counting would make these identical.
            assert fp_a1 != fp_b1

            await _seed_resume(isolated_db, "fp_ra3", uid_a, master=False)
            set_current_user({"user_id": uid_a})
            fp_a2 = await isolated_db.career_data_fingerprint()
            set_current_user({"user_id": uid_b})
            fp_b2 = await isolated_db.career_data_fingerprint()
            assert fp_a2 != fp_a1  # A's write changes A's snapshot
            assert fp_b2 == fp_b1  # ... and never B's
        finally:
            clear_current_user()

    async def test_reset_clears_only_the_callers_data(
        self, isolated_db, auth_env, auth_client, monkeypatch, tmp_path: Path
    ):
        from app.config import settings

        monkeypatch.setattr(settings, "data_dir", tmp_path)

        owner = await _signup(auth_client, "alice@example.com", "alice")
        async with await _client() as client_b:
            member = await _signup(client_b, "bob@example.com", "bob")

            await _seed_resume(isolated_db, "reset_ra", owner["user_id"], master=True)
            await _seed_resume(
                isolated_db, "reset_rb", member["user_id"], master=True
            )

            resp = await auth_client.post(
                "/api/v1/config/reset", json={"confirm": "RESET_ALL_DATA"}
            )
            assert resp.status_code == 200, resp.text

            # The bulk ORM DELETE honoured the scope: caller gone, other kept.
            assert await _resume_exists(isolated_db, "reset_ra") is False
            assert await _resume_exists(isolated_db, "reset_rb") is True


class TestApiKeyIsolation:
    async def test_keys_of_one_user_are_invisible_and_undeletable_by_another(
        self, isolated_db, auth_env, auth_client
    ):
        await _signup(auth_client, "alice@example.com", "alice")
        async with await _client() as client_b:
            await _signup(client_b, "bob@example.com", "bob")

            put = await auth_client.post(
                "/api/v1/config/api-keys", json={"openai": "sk-alice-1234567890"}
            )
            assert put.status_code == 200, put.text

            def openai_status(body: dict) -> dict:
                return next(p for p in body["providers"] if p["provider"] == "openai")

            a_view = openai_status(
                (await auth_client.get("/api/v1/config/api-keys")).json()
            )
            b_view = openai_status(
                (await client_b.get("/api/v1/config/api-keys")).json()
            )
            assert a_view["configured"] is True
            assert a_view["masked_key"] is not None
            assert b_view["configured"] is False  # never sees the other key

            # B's delete can't touch A's row (PK is (user_id, provider)).
            deleted_by_b = await client_b.delete(
                "/api/v1/config/api-keys/openai"
            )
            assert deleted_by_b.status_code == 200
            a_view = openai_status(
                (await auth_client.get("/api/v1/config/api-keys")).json()
            )
            assert a_view["configured"] is True

            # A's own delete works.
            deleted_by_a = await auth_client.delete(
                "/api/v1/config/api-keys/openai"
            )
            assert deleted_by_a.status_code == 200
            a_view = openai_status(
                (await auth_client.get("/api/v1/config/api-keys")).json()
            )
            assert a_view["configured"] is False


class TestRagScoping:
    async def test_query_returns_only_the_current_identitys_chunks(
        self, auth_env, monkeypatch
    ):
        from app.auth.context import clear_current_user, set_current_user
        from app.config import settings
        from app.services import rag as rag_mod
        from app.services.rag import Chunk, RAGIndex

        async def _embed(_text: str) -> list[float]:
            return [1.0, 0.0, 0.0]

        monkeypatch.setattr(rag_mod, "embed_text", _embed)

        index = RAGIndex()
        index.resumes = [
            {
                "chunk": Chunk(
                    "alice likes python",
                    {"user_id": "rag-a"},
                    source_id="res-a",
                    source_type="resume",
                ),
                "embedding": [1.0, 0.0, 0.0],
            },
            {
                "chunk": Chunk(
                    "bob enjoys rust",
                    {"user_id": "rag-b"},
                    source_id="res-b",
                    source_type="resume",
                ),
                "embedding": [0.0, 1.0, 0.0],
            },
        ]
        await index._rebuild_indices()
        index._indexed = True

        async def _search_as(uid: str | None) -> set[str]:
            if uid is None:
                clear_current_user()
            else:
                set_current_user({"user_id": uid})
            results = await index.query(
                "python",
                rerank=False,
                include_jobs=False,
                include_memories=False,
                include_skills=False,
            )
            return {chunk.source_id for chunk, _ in results.get("resumes", [])}

        try:
            # Scoped to the caller — never the other account's chunks.
            assert await _search_as("rag-a") == {"res-a"}
            assert await _search_as("rag-b") == {"res-b"}
            # Auth on but anonymous: fail closed, not open.
            assert await _search_as(None) == set()

            # Auth off: byte-for-byte legacy behaviour (everything visible).
            monkeypatch.setattr(settings, "auth_enabled", False)
            assert await _search_as("rag-a") == {"res-a", "res-b"}
        finally:
            clear_current_user()


class TestMcpStateOwnership:
    async def test_state_minted_for_one_user_cannot_be_claimed_by_another(
        self, isolated_db
    ):
        from app.services.mcp.oauth.state import (
            generate_oauth_state,
            validate_oauth_state,
        )

        state = await generate_oauth_state(
            user_id="mcp-a",
            server_id="srv-1",
            code_verifier="verifier",
            redirect_uri="http://localhost/cb",
        )
        wrong = await validate_oauth_state(
            state, expected_user_id="mcp-b", expected_server_id="srv-1"
        )
        assert isinstance(wrong, str)  # ownership failure (or consumed replay)

        fresh = await generate_oauth_state(
            user_id="mcp-a",
            server_id="srv-1",
            code_verifier="verifier",
            redirect_uri="http://localhost/cb",
        )
        ok = await validate_oauth_state(
            fresh, expected_user_id="mcp-a", expected_server_id="srv-1"
        )
        assert not isinstance(ok, str)
        assert ok.user_id == "mcp-a"


class TestCareerCacheBleed:
    async def test_bundle_cache_never_serves_another_account(
        self, isolated_career_db, auth_env, monkeypatch
    ):
        from app.auth.context import clear_current_user, set_current_user
        from app.services import career_profile as cp

        uid_a, uid_b = "career-a", "career-b"
        async with isolated_career_db._session() as session:
            session.add(CareerSkill(skill_id="sk-a", name="Alpha", user_id=uid_a))
            session.add(CareerSkill(skill_id="sk-b", name="Beta", user_id=uid_b))
            await session.commit()

        # Force identical fingerprints (two symmetric/empty accounts). With
        # stamp-only keying, B's build would be served A's cached bundle here.
        async def _same_stamp() -> str:
            return "same-stamp"

        monkeypatch.setattr(
            isolated_career_db, "career_data_fingerprint", _same_stamp
        )

        def _names(bundle: dict) -> set[str]:
            return {s["name"] for s in bundle["skills"]}

        try:
            set_current_user({"user_id": uid_a})
            mem_a = await cp.build_career_memory()
            set_current_user({"user_id": uid_b})
            mem_b = await cp.build_career_memory()
            set_current_user({"user_id": uid_a})
            mem_a_again = await cp.build_career_memory()
        finally:
            clear_current_user()

        assert _names(mem_a) == {"Alpha"}
        assert _names(mem_b) == {"Beta"}  # would be {"Alpha"} without (uid, …)
        assert _names(mem_a_again) == {"Alpha"}  # B's build didn't evict A
