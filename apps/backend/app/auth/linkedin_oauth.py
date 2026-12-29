"""LinkedIn OAuth login flow — OpenID Connect with PKCE & single-use state."""

import base64, hashlib, json, re, secrets
from urllib.parse import urlencode
import httpx
from fastapi import Request, Response
from fastapi.responses import RedirectResponse
from app import crypto
from app.auth.sessions import issue_session, set_auth_cookies, set_last_login_cookie
from app.auth.tokens import AUTH_STATE_TTL, hash_token, iso_in, mint_token
from app.config import settings
from app.database import db

LINKEDIN_AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
LINKEDIN_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
LINKEDIN_USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
STATE_COOKIE = "rm_oauth_state"
PROVIDER = "linkedin"


def enabled() -> bool:
    return bool(settings.linkedin_client_id and settings.linkedin_client_secret)


def _redirect_uri(request: Request) -> str:
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    if host:
        return f"{proto}://{host}/api/v1/auth/linkedin/callback"
    return str(request.base_url).rstrip("/") + "/api/v1/auth/linkedin/callback"


def _pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def _state_cookie(response: Response, state: str) -> None:
    response.set_cookie(STATE_COOKIE, state, max_age=int(AUTH_STATE_TTL.total_seconds()), httponly=True, samesite="lax", secure=bool(settings.auth_cookie_secure), path="/")


async def start_login(request: Request) -> RedirectResponse:
    state = mint_token()
    verifier = secrets.token_urlsafe(64)
    await db.create_auth_state(state_hash=hash_token(state), kind="linkedin_login", payload_enc=crypto.encrypt(json.dumps({"verifier": verifier})), expires_at=iso_in(AUTH_STATE_TTL))
    params = {"client_id": settings.linkedin_client_id, "redirect_uri": _redirect_uri(request), "response_type": "code", "scope": "openid profile email", "state": state, "code_challenge": _pkce_challenge(verifier), "code_challenge_method": "S256"}
    redirect = RedirectResponse(f"{LINKEDIN_AUTH_URL}?{urlencode(params)}")
    _state_cookie(redirect, state)
    return redirect


async def _exchange_code(request: Request, code: str, verifier: str) -> dict:
    async with httpx.AsyncClient(timeout=15.0) as client:
        t_resp = await client.post(LINKEDIN_TOKEN_URL, data={"grant_type": "authorization_code", "code": code, "client_id": settings.linkedin_client_id, "client_secret": settings.linkedin_client_secret, "redirect_uri": _redirect_uri(request), "code_verifier": verifier})
        t_resp.raise_for_status()
        token = t_resp.json()["access_token"]
        u_resp = await client.get(LINKEDIN_USERINFO_URL, headers={"Authorization": f"Bearer {token}"})
        u_resp.raise_for_status()
        return u_resp.json()


async def finish_login(request: Request) -> RedirectResponse:
    frontend = settings.frontend_url.rstrip("/")
    state, code, cookie_state = request.query_params.get("state", ""), request.query_params.get("code", ""), request.cookies.get(STATE_COOKIE, "")
    if not state or not code or not cookie_state or not secrets.compare_digest(state, cookie_state):
        return RedirectResponse(f"{frontend}/login?error=linkedin_invalid_state")
    if await db.claim_auth_state(hash_token(state)) != "claimed":
        return RedirectResponse(f"{frontend}/login?error=linkedin_invalid_state")
    row = await db.get_auth_state(hash_token(state))
    verifier = json.loads(crypto.decrypt(row.get("payload_enc") or "") or "{}").get("verifier", "") if row else ""
    try:
        userinfo = await _exchange_code(request, code, verifier)
    except Exception:
        return RedirectResponse(f"{frontend}/login?error=linkedin_exchange_failed")
    subject, email = str(userinfo.get("sub") or ""), str(userinfo.get("email") or "").strip().casefold()
    if not subject or not email:
        return RedirectResponse(f"{frontend}/login?error=linkedin_no_email")
    identity = await db.get_identity(PROVIDER, subject)
    user = await db.get_user_by_id(identity["user_id"]) if identity else None
    if user is None:
        user = await db.get_user_by_email(email)
        if user is None:
            base = re.sub(r"[^a-z0-9_]", "", email.split("@")[0].casefold()) or "li_user"
            try:
                user = await db.create_user(email=email, username=base[:32], password_hash=None, role="member")
            except ValueError:
                user = await db.create_user(email=email, username=f"{base[:24]}_{secrets.token_hex(2)}", password_hash=None, role="member")
    if identity is None:
        await db.create_identity(user["user_id"], PROVIDER, subject, email)
        await db.record_auth_event("oauth_link", user_id=user["user_id"], detail=PROVIDER)
    access, refresh, _ = await issue_session(user, request, two_fa_passed=True, with_refresh=True)
    redirect = RedirectResponse(f"{frontend}{'/dashboard' if user.get('is_completed') else '/onboarding'}")
    set_auth_cookies(redirect, access=access, refresh=refresh)
    set_last_login_cookie(redirect, "linkedin")
    redirect.delete_cookie(STATE_COOKIE, httponly=True, samesite="lax", secure=bool(settings.auth_cookie_secure), path="/")
    await db.record_login_success(user["user_id"])
    await db.record_auth_event("login", user_id=user["user_id"], detail=PROVIDER)
    return redirect
