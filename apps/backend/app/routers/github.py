"""GitHub integration — OAuth flow + repos."""

from __future__ import annotations

import json
import logging
import secrets
import time
import urllib.parse
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from app.auth.context import get_user_id
from app.auth.tokens import AUTH_STATE_TTL, hash_token, iso_in
from app.config import settings
from app.schemas.github import (
    GitHubConfigResponse,
    GitHubConfigRequest,
    GitHubRepo,
    GitHubReposResponse,
    GitHubStatusResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/github", tags=["GitHub"])

# Token storage — per-user ``users`` column when auth is on (encrypted with
# the caller's DEK), legacy plaintext file only when auth is off (plan §7).
_token_dir = Path(__file__).resolve().parents[2] / "data"
_TOKEN_FILE = _token_dir / "github_token.json"

# GitHub OAuth app config — user registers their own at
# https://github.com/settings/developers → OAuth Apps → New
# Set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET in .env
# Fallback: instructions to create a personal access token

# In-process TTL cache for the repos response (the route fans out to ~200
# GitHub API calls for 100 repos; repos change rarely, so 10 minutes is safe).
# Keyed per identity (plan §7) — one user's repos never ride into another's.
_repos_cache: dict[str, tuple[float, GitHubReposResponse]] = {}
_REPOS_CACHE_TTL = 10 * 60.0


def _current_uid() -> str | None:
    """The caller's identity, or None (anonymous / auth-disabled → legacy file)."""
    return get_user_id() if settings.auth_enabled else None


def _repos_key() -> str:
    return _current_uid() or ""


def _cached_repos() -> GitHubReposResponse | None:
    """Return the caller's cached repos response if still fresh, else None."""
    key = _repos_key()
    entry = _repos_cache.get(key)
    if entry is None:
        return None
    stamped, response = entry
    if time.monotonic() - stamped > _REPOS_CACHE_TTL:
        _repos_cache.pop(key, None)
        return None
    return response


def _store_repos_cache(response: GitHubReposResponse) -> None:
    """Store the repos response for the caller with a fresh timestamp."""
    _repos_cache[_repos_key()] = (time.monotonic(), response)


def _invalidate_repos_cache() -> None:
    """Drop the caller's cached repos response (token changed or expired)."""
    _repos_cache.pop(_repos_key(), None)


def _read_legacy_file() -> dict | None:
    """Read the legacy plaintext token file (auth-disabled mode only)."""
    try:
        if _TOKEN_FILE.exists():
            return json.loads(_TOKEN_FILE.read_text())
    except Exception:
        pass
    return None


async def _load_token() -> dict | None:
    """Load the caller's stored GitHub data (plan §7).

    Authenticated callers read their own ``users`` column (DEK-encrypted
    JSON, same shape the file used); anonymous / auth-disabled contexts read
    the legacy plaintext file.
    """
    uid = _current_uid()
    if uid is None:
        return _read_legacy_file()

    from app.crypto import decrypt_any
    from app.database import db

    row = await db.get_user_github(uid)
    if row is None:
        return None
    try:
        data = json.loads(decrypt_any(uid, row["token_enc"]) or "")
    except Exception:
        logger.warning("Failed to decrypt stored GitHub token")
        return None
    if not isinstance(data, dict):
        return None
    if row.get("login") and "user" not in data:
        data["user"] = row["login"]
    return data


async def _save_token(data: dict) -> None:
    """Merge ``data`` into the caller's GitHub store.

    Merge (not replace): starting a new OAuth flow must not clobber a stored
    access token, and storing the token must not leave the store empty.
    """
    uid = _current_uid()
    if uid is None:
        merged = {**(_read_legacy_file() or {}), **data}
        _TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        _TOKEN_FILE.write_text(json.dumps(merged, indent=2))
        return

    from app.crypto import encrypt_for_user
    from app.database import db

    merged = {**((await _load_token()) or {}), **data}
    sealed = encrypt_for_user(uid, json.dumps(merged))
    await db.set_user_github(uid, sealed, merged.get("user"))


async def _delete_token() -> None:
    """Delete the caller's GitHub store."""
    uid = _current_uid()
    if uid is None:
        try:
            _TOKEN_FILE.unlink(missing_ok=True)
        except Exception:
            pass
        return

    from app.database import db

    await db.clear_user_github(uid)


async def _get_token() -> str | None:
    """Get a valid GitHub access token."""
    data = await _load_token()
    if not data:
        return None
    token = data.get("access_token")
    if not token:
        return None
    return token


async def _github_api(url: str, token: str) -> dict | list:
    """Call the GitHub API with a token."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=15.0,
        )
        if resp.status_code == 401:
            raise RuntimeError("Token expired or invalid")
        resp.raise_for_status()
        return resp.json()


def _get_client_id() -> str:
    from app.config_cache import load_config

    return settings.github_client_id or str(load_config().get("github_client_id") or "")


def _get_client_secret() -> str:
    from app.config import get_api_keys_from_config

    return settings.github_client_secret or get_api_keys_from_config().get("github_client_secret", "")


@router.get("/config", response_model=GitHubConfigResponse)
@router.get("/github/config", response_model=GitHubConfigResponse)
async def get_github_config() -> GitHubConfigResponse:
    """Get GitHub OAuth application configuration."""
    return GitHubConfigResponse(
        client_id=_get_client_id(),
        has_client_secret=bool(_get_client_secret()),
    )


@router.put("/config", response_model=GitHubConfigResponse)
@router.put("/github/config", response_model=GitHubConfigResponse)
async def update_github_config(request: GitHubConfigRequest) -> GitHubConfigResponse:
    """Update GitHub OAuth application configuration."""
    from app.config import get_api_keys_from_config, save_api_keys_to_config, save_config_file
    from app.config_cache import load_config

    if request.client_id is not None:
        cfg = load_config()
        cfg["github_client_id"] = request.client_id.strip()
        save_config_file(cfg)

    if request.client_secret is not None:
        keys = get_api_keys_from_config()
        trimmed = request.client_secret.strip()
        if trimmed:
            keys["github_client_secret"] = trimmed
        elif "github_client_secret" in keys:
            del keys["github_client_secret"]
        save_api_keys_to_config(keys)

    return GitHubConfigResponse(
        client_id=_get_client_id(),
        has_client_secret=bool(_get_client_secret()),
    )


@router.get("/status", response_model=GitHubStatusResponse)
@router.get("/github/status", response_model=GitHubStatusResponse)
async def github_status() -> GitHubStatusResponse:
    """Check if GitHub is connected via OAuth token."""
    token = await _get_token()
    if not token:
        return GitHubStatusResponse(
            installed=False,
            authenticated=False,
            message="Not connected. Click 'Connect GitHub' to authorize.",
        )
    try:
        user_data = await _github_api("https://api.github.com/user", token)
        return GitHubStatusResponse(
            installed=True,
            authenticated=True,
            user=user_data.get("login"),
            message=f"Connected as {user_data.get('login')}",
        )
    except Exception as exc:
        return GitHubStatusResponse(
            installed=True,
            authenticated=False,
            message=f"Connection expired: {exc}",
        )


@router.get("/auth-url")
@router.get("/github/auth-url")
async def github_auth_url() -> dict:
    """Generate GitHub OAuth authorization URL."""
    client_id = _get_client_id()
    if not client_id:
        return {
            "url": None,
            "error": "GitHub OAuth not configured. Set GITHUB_CLIENT_ID in .env, "
            "or create a Personal Access Token at https://github.com/settings/tokens "
            "and use the manual token entry.",
        }

    state = secrets.token_urlsafe(32)
    # Single-use, TTL'd state row in the shared auth_state table (plan §4.2)
    # instead of plaintext inside the token file; the callback claims it
    # before the code exchange.
    from app.database import db

    await db.create_auth_state(
        state_hash=hash_token(state),
        kind="github_login",
        expires_at=iso_in(AUTH_STATE_TTL),
        user_id=_current_uid(),
    )

    params = {
        "client_id": client_id,
        "redirect_uri": f"{settings.frontend_url}/settings",
        "scope": "read:user repo",
        "state": state,
    }
    url = f"https://github.com/login/oauth/authorize?{urllib.parse.urlencode(params)}"
    return {"url": url, "state": state}


@router.post("/callback")
@router.post("/github/callback")
async def github_callback(request: Request) -> dict:
    """Handle GitHub OAuth callback (or manual token entry)."""
    body = await request.json()
    code = body.get("code")
    token = body.get("token")

    # Manual token flow
    if token:
        try:
            user_data = await _github_api("https://api.github.com/user", token)
            await _save_token({"access_token": token, "user": user_data.get("login")})
            _invalidate_repos_cache()
            return {
                "authenticated": True,
                "user": user_data.get("login"),
                "message": f"Connected as {user_data.get('login')}",
            }
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid token: {exc}",
            )

    # OAuth code flow
    if not code:
        raise HTTPException(status_code=400, detail="Missing code or token")

    state = body.get("state")
    if not state:
        raise HTTPException(status_code=400, detail="Missing state")

    from app.database import db

    # Single-use claim BEFORE the code exchange (plan §4.2) — mirrors the
    # Google flow; a replayed or cross-user state never reaches GitHub.
    claim = await db.claim_auth_state(hash_token(state))
    state_row = await db.get_auth_state(hash_token(state))
    if (
        claim != "claimed"
        or state_row is None
        or state_row.get("kind") != "github_login"
        or (state_row.get("user_id") or None) != _current_uid()
    ):
        raise HTTPException(status_code=400, detail="Invalid or expired state")

    client_id = _get_client_id()
    client_secret = _get_client_secret()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=500,
            detail="GitHub OAuth not configured",
        )

    async with httpx.AsyncClient() as client:
        resp = await client.post(
            "https://github.com/login/oauth/access_token",
            json={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
            },
            headers={"Accept": "application/json"},
            timeout=15.0,
        )
        data = resp.json()

    access_token = data.get("access_token")
    if not access_token:
        raise HTTPException(
            status_code=400,
            detail=f"OAuth failed: {data.get('error_description', 'Unknown error')}",
        )

    user_data = await _github_api("https://api.github.com/user", access_token)
    await _save_token({"access_token": access_token, "user": user_data.get("login")})
    _invalidate_repos_cache()

    return {
        "authenticated": True,
        "user": user_data.get("login"),
        "message": f"Connected as {user_data.get('login')}",
    }


@router.post("/disconnect")
@router.post("/github/disconnect")
async def github_disconnect() -> dict:
    """Disconnect GitHub — remove stored token."""
    await _delete_token()
    _invalidate_repos_cache()
    return {"authenticated": False, "message": "Disconnected from GitHub"}


def _generate_description(name: str, languages: list[str], topics: list[str]) -> str:
    """Generate a description from repo metadata when none exists."""
    import re

    # Clean up the repo name
    clean = re.sub(r"[-_]+", " ", name)
    # Insert space before uppercase letters (camelCase)
    clean = re.sub(r"([a-z])([A-Z])", r"\1 \2", clean)
    # Remove dots, special chars
    clean = re.sub(r"[^a-zA-Z0-9 ]", "", clean).strip()
    clean = re.sub(r"\s+", " ", clean)

    # Skip github.io suffixes
    clean = re.sub(r"\s*github\s*io\s*$", "", clean, flags=re.IGNORECASE).strip()

    # Build description
    parts: list[str] = []
    if clean:
        title = clean[0].upper() + clean[1:]
        if len(title) > 60:
            title = title[:57] + "..."
        parts.append(title)

    stack: list[str] = []
    if topics:
        stack.extend(topics[:3])
    if languages:
        stack.extend(l for l in languages[:3] if l not in stack)
    if stack:
        parts.append("Built with " + ", ".join(stack[:4]))

    return ". ".join(parts) + "." if parts else ""


@router.get("/repos", response_model=GitHubReposResponse)
@router.get("/github/repos", response_model=GitHubReposResponse)
async def github_repos() -> GitHubReposResponse:
    """Fetch the authenticated user's GitHub repositories with languages and topics.

    Responses are cached in-process for 10 minutes (the fetch fans out to
    hundreds of GitHub API calls); the cache is invalidated whenever the
    token changes or expires.
    """
    token = await _get_token()
    if not token:
        raise HTTPException(status_code=401, detail="Not connected to GitHub")

    cached = _cached_repos()
    if cached is not None:
        return cached

    try:
        raw_repos = await _github_api(
            "https://api.github.com/user/repos?per_page=100&sort=updated",
            token,
        )

        # Fetch languages and READMEs in parallel (max 10 concurrent)
        import asyncio

        sem = asyncio.Semaphore(10)

        async def fetch_langs(url: str) -> list[str]:
            async with sem:
                try:
                    data = await _github_api(url, token)
                    return list(data.keys())[:8]
                except Exception:
                    return []

        async def fetch_readme(owner: str, repo_name: str) -> str:
            async with sem:
                try:
                    url = f"https://api.github.com/repos/{owner}/{repo_name}/readme"
                    data = await _github_api(url, token)
                    import base64
                    content = base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
                    # Truncate to first 2000 chars — enough for a useful
                    # README snapshot when importing repos into the career
                    # graph, still bounded for LLM context.
                    return content[:2000]
                except Exception:
                    return ""

        # Get username for README URLs
        user_data = await _github_api("https://api.github.com/user", token)
        username = user_data.get("login", "")

        lang_tasks = [
            fetch_langs(r["languages_url"])
            for r in raw_repos
            if r.get("languages_url")
        ]
        readme_tasks = [
            fetch_readme(username, r["name"])
            for r in raw_repos
        ]
        all_langs, all_readmes = await asyncio.gather(
            asyncio.gather(*lang_tasks),
            asyncio.gather(*readme_tasks),
        )

        repos = []
        for idx, r in enumerate(raw_repos):
            # Languages from parallel fetch
            langs = all_langs[idx] if idx < len(all_langs) else []
            if not langs and r.get("language"):
                langs = [r["language"]]

            # README from parallel fetch
            readme = all_readmes[idx] if idx < len(all_readmes) else ""

            # Topics/frameworks from repo data
            topics = r.get("topics", []) or []

            # Skip empty repos (no size, no languages, no topics, no original description)
            size = r.get("size", 0)
            has_description = bool(r.get("description"))
            if size == 0 and not langs and not topics and not has_description:
                continue

            repos.append(
                GitHubRepo(
                    name=r.get("name", ""),
                    description=r.get("description") or _generate_description(r.get("name", ""), langs, topics),
                    visibility=r.get("visibility", "public").upper(),
                    url=r.get("html_url", ""),
                    pushed_at=r.get("pushed_at"),
                    stargazer_count=r.get("stargazers_count", 0),
                    is_fork=r.get("fork", False),
                    is_archived=r.get("archived", False),
                    languages=langs,
                    topics=topics,
                    readme=readme,
                )
            )
        response = GitHubReposResponse(repos=repos, total=len(repos))
        _store_repos_cache(response)
        return response
    except RuntimeError as exc:
        if "401" in str(exc) or "expired" in str(exc).lower():
            await _delete_token()
            _invalidate_repos_cache()
            raise HTTPException(status_code=401, detail="GitHub token expired")
        raise HTTPException(status_code=500, detail=f"Failed to fetch repos: {exc}")
