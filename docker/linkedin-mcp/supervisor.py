"""Taylor LinkedIn MCP supervisor.

Runs inside the official mcp-server-linkedin container. Hosts one upstream
mcp-server-linkedin process per Taylor user (lazy start, idle stop) and
proxies MCP streamable-HTTP traffic to it. Admin routes let the Taylor
backend seed/inspect/remove per-user LinkedIn sessions.

Session files live under the configured instances dir:
  <instances>/<user_id>/profile/   Chromium profile (must be non-empty)
  <instances>/<user_id>/cookies.json
  <instances>/<user_id>/source-state.json
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
import re
import secrets
import shutil
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("linkedin-mcp.supervisor")

SUPERVISOR_PORT = int(os.environ.get("LINKEDIN_MCP_SUPERVISOR_PORT", "8080"))
INSTANCES_DIR = Path(
    os.environ.get(
        "LINKEDIN_MCP_INSTANCES_DIR", "/home/pwuser/.linkedin-mcp/instances"
    )
).resolve()
PORT_BASE = int(os.environ.get("LINKEDIN_MCP_PORT_BASE", "3101"))
MAX_INSTANCES = int(os.environ.get("LINKEDIN_MCP_MAX_INSTANCES", "10"))
IDLE_SECONDS = int(os.environ.get("LINKEDIN_MCP_IDLE_SECONDS", "1800"))

VENV_PYTHON = "/app/.venv/bin/python"
SEED_SCRIPT = "/app/seed_session.py"

USER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
STARTUP_TIMEOUT_SECONDS = 90
STOP_GRACE_SECONDS = 10

# Hop-by-hop headers must not be forwarded by the proxy (RFC 9110 §7.6.1).
_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


def _read_admin_token() -> str:
    token_file = os.environ.get("LINKEDIN_MCP_ADMIN_TOKEN_FILE", "")
    if token_file and Path(token_file).exists():
        return Path(token_file).read_text(encoding="utf-8").strip()
    return os.environ.get("LINKEDIN_MCP_ADMIN_TOKEN", "")


ADMIN_TOKEN = _read_admin_token()


def _check_admin(request: Request) -> None:
    """Raise HTTPException-equivalent if the admin token is missing/wrong."""
    auth = request.headers.get("authorization", "")
    if not ADMIN_TOKEN or not auth.startswith("Bearer "):
        raise _err(401, "unauthorized")
    if not secrets.compare_digest(auth[len("Bearer ") :], ADMIN_TOKEN):
        raise _err(401, "unauthorized")


def _err(status: int, detail: str) -> HTTPException:
    return HTTPException(status, detail)


class HTTPException(Exception):
    def __init__(self, status: int, detail: str) -> None:
        self.status = status
        self.detail = detail


def _validate_user_id(user_id: str) -> str:
    if not USER_ID_RE.match(user_id):
        raise _err(400, "invalid user_id")
    return user_id


def _user_dir(user_id: str) -> Path:
    return INSTANCES_DIR / user_id


def _profile_dir(user_id: str) -> Path:
    return _user_dir(user_id) / "profile"


def _session_seeded(user_id: str) -> bool:
    root = _user_dir(user_id)
    profile = _profile_dir(user_id)
    return (
        (root / "cookies.json").exists()
        and (root / "source-state.json").exists()
        and profile.is_dir()
        and any(profile.iterdir())
    )


@dataclass
class Instance:
    user_id: str
    port: int
    process: asyncio.subprocess.Process | None = None
    last_used: float = field(default_factory=time.monotonic)
    start_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def alive(self) -> bool:
        return self.process is not None and self.process.returncode is None


class InstancePool:
    def __init__(self) -> None:
        self._instances: dict[str, Instance] = {}
        self._used_ports: set[int] = set()
        self._sweeper: asyncio.Task | None = None

    async def start(self) -> None:
        INSTANCES_DIR.mkdir(parents=True, exist_ok=True)
        self._sweeper = asyncio.create_task(self._sweep_loop())

    async def stop_all(self) -> None:
        if self._sweeper:
            self._sweeper.cancel()
            try:
                await self._sweeper
            except asyncio.CancelledError:
                pass
        for inst in list(self._instances.values()):
            await self._stop_instance(inst)

    def _alloc_port(self) -> int:
        for port in range(PORT_BASE, PORT_BASE + MAX_INSTANCES):
            if port not in self._used_ports:
                self._used_ports.add(port)
                return port
        raise _err(503, "instance capacity reached")

    def get(self, user_id: str) -> Instance | None:
        return self._instances.get(user_id)

    async def get_or_start(self, user_id: str) -> Instance:
        inst = self._instances.get(user_id)
        if inst is not None and inst.alive():
            inst.last_used = time.monotonic()
            return inst
        if inst is None:
            if not _session_seeded(user_id):
                raise _err(404, "no linkedin session for this user")
            if len(self._instances) >= MAX_INSTANCES:
                raise _err(503, "instance capacity reached")
            port = self._alloc_port()
            inst = Instance(user_id=user_id, port=port)
            self._instances[user_id] = inst
        async with inst.start_lock:
            if inst.alive():
                inst.last_used = time.monotonic()
                return inst
            await self._spawn(inst)
        inst.last_used = time.monotonic()
        return inst

    async def _spawn(self, inst: Instance) -> None:
        env = os.environ.copy()
        env["USER_DATA_DIR"] = str(_profile_dir(inst.user_id))
        env["LINKEDIN_MCP_CONTAINER"] = "true"
        cmd = [
            VENV_PYTHON,
            "-m",
            "linkedin_mcp_server",
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            str(inst.port),
            "--path",
            "/mcp",
            "--user-data-dir",
            str(_profile_dir(inst.user_id)),
            "--no-auto-import",
        ]
        log.info("starting instance user=%s port=%d", inst.user_id, inst.port)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            env=env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        inst.process = proc
        try:
            await self._wait_ready(inst.port)
        except asyncio.TimeoutError:
            await self._stop_instance(inst)
            raise _err(502, "instance failed to start")

    async def _wait_ready(self, port: int, timeout: float = STARTUP_TIMEOUT_SECONDS) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.close()
                await writer.wait_closed()
                return
            except OSError:
                await asyncio.sleep(0.5)
        raise asyncio.TimeoutError

    async def _stop_instance(self, inst: Instance) -> None:
        if inst.process is not None and inst.process.returncode is None:
            inst.process.send_signal(signal.SIGTERM)
            try:
                await asyncio.wait_for(inst.process.wait(), timeout=STOP_GRACE_SECONDS)
            except asyncio.TimeoutError:
                inst.process.kill()
                await inst.process.wait()
        inst.process = None
        self._used_ports.discard(inst.port)
        self._instances.pop(inst.user_id, None)
        log.info("stopped instance user=%s", inst.user_id)

    async def remove(self, user_id: str) -> None:
        inst = self._instances.get(user_id)
        if inst is not None:
            await self._stop_instance(inst)
        target = _user_dir(user_id)
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=True)

    async def _sweep_loop(self) -> None:
        while True:
            await asyncio.sleep(60)
            cutoff = time.monotonic() - IDLE_SECONDS
            for inst in list(self._instances.values()):
                if inst.last_used < cutoff:
                    log.info("idle stop user=%s", inst.user_id)
                    await self._stop_instance(inst)


POOL = InstancePool()


def _filter_request_headers(request: Request) -> dict[str, str]:
    return {
        k: v for k, v in request.headers.items() if k.lower() not in _HOP_BY_HOP
    }


def _filter_response_headers(headers: httpx.Headers) -> dict[str, str]:
    return {k: v for k, v in headers.items() if k.lower() not in _HOP_BY_HOP}


async def _seed_cookies(user_id: str, li_at: str, jsessionid: str) -> None:
    await POOL.remove(user_id)
    profile = _profile_dir(user_id)
    proc = await asyncio.create_subprocess_exec(
        VENV_PYTHON,
        SEED_SCRIPT,
        str(profile),
        li_at,
        jsessionid,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    if proc.returncode != 0:
        log.error("seed failed user=%s: %s", user_id, err.decode(errors="replace")[:500])
        raise _err(502, "failed to seed session")


async def healthz(request: Request) -> JSONResponse:
    return JSONResponse({"ok": True})


async def put_cookies(request: Request) -> JSONResponse:
    _check_admin(request)
    user_id = _validate_user_id(request.path_params["user_id"])
    body = await request.json()
    li_at = (body.get("li_at") or "").strip()
    jsessionid = (body.get("jsessionid") or "").strip()
    if not li_at:
        raise _err(400, "li_at is required")
    await _seed_cookies(user_id, li_at, jsessionid)
    return JSONResponse({"ok": True})


async def delete_instance(request: Request) -> JSONResponse:
    _check_admin(request)
    user_id = _validate_user_id(request.path_params["user_id"])
    await POOL.remove(user_id)
    return JSONResponse({"ok": True})


async def instance_status(request: Request) -> JSONResponse:
    _check_admin(request)
    user_id = _validate_user_id(request.path_params["user_id"])
    inst = POOL.get(user_id)
    return JSONResponse(
        {
            "user_id": user_id,
            "running": inst is not None and inst.alive(),
            "session_seeded": _session_seeded(user_id),
        }
    )


async def mcp_proxy(request: Request) -> Response:
    _check_admin(request)
    user_id = _validate_user_id(request.path_params["user_id"])
    inst = await POOL.get_or_start(user_id)
    inst.last_used = time.monotonic()
    target = f"http://127.0.0.1:{inst.port}/mcp"
    body = await request.body()
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(300.0, connect=10.0), trust_env=False
    ) as client:
        upstream_req = client.build_request(
            request.method,
            target,
            headers=_filter_request_headers(request),
            content=body,
        )
        try:
            upstream_resp = await client.send(upstream_req, stream=True)
        except httpx.HTTPError as exc:
            log.error("proxy error user=%s: %s", user_id, exc)
            return JSONResponse({"error": "upstream unavailable"}, status_code=502)
        return StreamingResponse(
            upstream_resp.aiter_raw(),
            status_code=upstream_resp.status_code,
            headers=_filter_response_headers(upstream_resp.headers),
            background=_close_response(upstream_resp),
        )


async def _close_response(resp: httpx.Response) -> None:
    await resp.aclose()


@asynccontextmanager
async def lifespan(app: Starlette):
    await POOL.start()
    if not ADMIN_TOKEN:
        log.warning(
            "LINKEDIN_MCP_ADMIN_TOKEN(_FILE) is empty — all admin routes will reject"
        )
    yield
    await POOL.stop_all()


app = Starlette(
    routes=[
        Route("/healthz", healthz, methods=["GET"]),
        Route("/admin/instances/{user_id}", instance_status, methods=["GET"]),
        Route("/admin/instances/{user_id}", delete_instance, methods=["DELETE"]),
        Route("/admin/instances/{user_id}/cookies", put_cookies, methods=["PUT"]),
        Route("/instances/{user_id}/mcp", mcp_proxy, methods=["GET", "POST", "DELETE", "OPTIONS"]),
    ],
    lifespan=lifespan,
)


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=SUPERVISOR_PORT, log_level="info")


if __name__ == "__main__":
    main()
