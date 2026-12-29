"""Seed a per-user LinkedIn MCP auth root from pasted cookies.

Runs under the image's uv venv so it can reuse upstream's own session-state
writers (correct runtime id, canonical paths, secure modes) instead of
re-deriving their formats.

Usage: seed_session.py <user-data-dir> <li_at> [jsessionid]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

# Client-side expiry only controls when the browser stops *sending* the
# cookie; LinkedIn validates li_at server-side. A decade keeps the jar
# stable across profile restarts without implying anything to LinkedIn.
_EXPIRES_EPOCH = time.time() + 10 * 365 * 24 * 3600


def _cookie(name: str, value: str) -> dict[str, object]:
    return {
        "name": name,
        "value": value,
        "domain": ".linkedin.com",
        "path": "/",
        "expires": _EXPIRES_EPOCH,
        "httpOnly": True,
        "secure": True,
        "sameSite": "Lax",
    }


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: seed_session.py <user-data-dir> <li_at> [jsessionid]", file=sys.stderr)
        return 2

    user_data_dir = Path(sys.argv[1])
    li_at = sys.argv[2].strip()
    jsessionid = sys.argv[3].strip() if len(sys.argv) > 3 else ""

    if not li_at:
        print("li_at is required", file=sys.stderr)
        return 2

    from linkedin_mcp_server.session_state import (
        canonical,
        portable_cookie_path,
        write_source_state,
    )

    profile_dir = canonical(user_data_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    # _auth_ready() requires a non-empty profile dir before the first browser
    # launch; Chromium initializes its own store around this marker.
    (profile_dir / ".taylor-seeded").write_text("seeded\n", encoding="utf-8")

    cookies = [_cookie("li_at", li_at)]
    if jsessionid:
        cookies.append(_cookie("JSESSIONID", jsessionid))

    cookie_path = portable_cookie_path(profile_dir)
    cookie_path.write_text(json.dumps(cookies, indent=2), encoding="utf-8")
    cookie_path.chmod(0o600)

    # Marks the session generation and records this container as its source
    # runtime, so the server opens the profile directly instead of bridging.
    write_source_state(profile_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
