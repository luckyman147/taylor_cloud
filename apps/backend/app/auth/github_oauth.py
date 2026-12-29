"""GitHub OAuth login flow — state verification, auto-linking, and user provisioning."""

import re
import secrets
from urllib.parse import urlencode
import httpx
from fastapi import Request, Response
from fastapi.responses import RedirectResponse
from app.auth.sessions import issue_session, set_auth_cookies, set_last_login_cookie
from app.auth.tokens import AUTH_STATE_TTL, hash_token, iso_in, mint_token
from app.config import settings
from app.database import db

AUTH_URL, TOKEN_URL = "https://github.com/login/oauth/authorize", "https://github.com/login/oauth/access_token"
USER_URL, EMAILS_URL = "https://api.github.com/user", "https://api.github.com/user/emails"
STATE_COOKIE, PROVIDER = "rm_oauth_state", "github"


def enabled() -> bool:
    return bool(settings.github_client_id and settings.github_client_secret)


def _redirect_uri(request: Request) -> str:
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{proto}://{host}/api/v1/auth/github/callback" if host else f"{str(request.base_url).rstrip('/')}/api/v1/auth/github/callback"


def _state_cookie(response: Response, state: str) -> None:
    response.set_cookie(STATE_COOKIE, state, max_age=int(AUTH_STATE_TTL.total_seconds()), httponly=True, samesite="lax", secure=bool(settings.auth_cookie_secure), path="/")


async def start_login(request: Request) -> RedirectResponse:
    state = mint_token()
    await db.create_auth_state(state_hash=hash_token(state), kind="github_login", payload_enc=None, expires_at=iso_in(AUTH_STATE_TTL))
    params = {"client_id": settings.github_client_id, "redirect_uri": _redirect_uri(request), "scope": "read:user user:email", "state": state, "prompt": "select_account"}
    redirect = RedirectResponse(f"{AUTH_URL}?{urlencode(params)}")
    _state_cookie(redirect, state)
    return redirect


async def _exchange_code(request: Request, code: str) -> dict:
    async with httpx.AsyncClient(timeout=15.0) as client:
        t_resp = await client.post(TOKEN_URL, data={"client_id": settings.github_client_id, "client_secret": settings.github_client_secret, "code": code, "redirect_uri": _redirect_uri(request)}, headers={"Accept": "application/json"})
        t_resp.raise_for_status()
        token = t_resp.json().get("access_token")
        u_resp = await client.get(USER_URL, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        u_resp.raise_for_status()
        user_data = u_resp.json()
        e_resp = await client.get(EMAILS_URL, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
        if e_resp.is_success:
            emails = e_resp.json()
            primary = next((e["email"] for e in emails if e.get("primary") and e.get("verified")), None)
            if primary:
                user_data["email"] = primary
        return user_data


async def finish_login(request: Request) -> RedirectResponse:
    frontend = settings.frontend_url.rstrip("/")
    state, code, cookie_state = request.query_params.get("state", ""), request.query_params.get("code", ""), request.cookies.get(STATE_COOKIE, "")
    if not state or not code or not cookie_state or not secrets.compare_digest(state, cookie_state):
        return RedirectResponse(f"{frontend}/login?error=github_invalid_state")
    if await db.claim_auth_state(hash_token(state)) != "claimed":
        return RedirectResponse(f"{frontend}/login?error=github_invalid_state")
    try:
        userinfo = await _exchange_code(request, code)
    except Exception:
        return RedirectResponse(f"{frontend}/login?error=github_exchange_failed")
    subject, email = str(userinfo.get("id") or ""), str(userinfo.get("email") or "").strip().casefold()
    if not subject or not email:
        return RedirectResponse(f"{frontend}/login?error=github_no_email")
    identity = await db.get_identity(PROVIDER, subject)
    user = await db.get_user_by_id(identity["user_id"]) if identity else None
    if user is None:
        user = await db.get_user_by_email(email)
        if user is None:
            base = re.sub(r"[^a-z0-9_]", "", userinfo.get("login", "").casefold()) or "gh_user"
            try:
                user = await db.create_user(email=email, username=base[:32], password_hash=None, role="member")
            except ValueError:
                user = await db.create_user(email=email, username=f"{base[:24]}_{secrets.token_hex(2)}", password_hash=None, role="member")
    if identity is None:
        try:
            await db.create_identity(user["user_id"], PROVIDER, subject, email)
        except ValueError:
            pass
        await db.record_auth_event("oauth_link", user_id=user["user_id"], detail=PROVIDER)
    access, refresh, _ = await issue_session(user, request, two_fa_passed=True, with_refresh=True)
    redirect = RedirectResponse(f"{frontend}{'/dashboard' if user.get('is_completed') else '/onboarding'}")
    set_auth_cookies(redirect, access=access, refresh=refresh)
    set_last_login_cookie(redirect, "github")
    redirect.delete_cookie(STATE_COOKIE, httponly=True, samesite="lax", secure=bool(settings.auth_cookie_secure), path="/")
    redirect.set_cookie(STATE_COOKIE, "", max_age=0, expires="Thu, 01 Jan 1970 00:00:00 GMT", httponly=True, samesite="lax", secure=bool(settings.auth_cookie_secure), path="/")
    await db.record_login_success(user["user_id"])
    await db.record_auth_event("login", user_id=user["user_id"], detail=PROVIDER)
    return redirect
