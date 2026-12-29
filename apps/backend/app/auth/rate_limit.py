"""Attempt counters + lockout backoff (auth plan §4.4).

In-memory sliding windows keyed ``(scope, key)`` — safe under this repo's
single-worker assumption (documented; multi-worker deployments would need a
shared store, out of scope). Applied to register/login/2FA/refresh paths.

Per-identifier counters always fire, **including for unknown identifiers**,
so responses are identical for real and fake accounts (no existence oracle).

Lockout persistence lives on the user row (``users.locked_until``) so it
survives restarts; :func:`lockout_until` computes the exponential backoff
given the account's cumulative failure count.
"""

import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

# Limits (plan §4.4; module constants — no env knobs by decision).
LOGIN_ACCOUNT_LIMIT = 5
LOGIN_WINDOW_S = 900          # 15 min
LOGIN_IP_LIMIT = 30
REGISTER_IP_LIMIT = 10
REGISTER_WINDOW_S = 3600
REFRESH_IP_LIMIT = 120
REFRESH_WINDOW_S = 60
VERIFY_IP_LIMIT = 20            # verify-link clicks (email clients prefetch)
VERIFY_WINDOW_S = 3600
RESEND_IP_LIMIT = 6             # resend-verification requests per IP
RESEND_ACCOUNT_LIMIT = 3        # ... and per target email
RESEND_WINDOW_S = 900
LOCKOUT_BASE_S = 300          # 5 min after the first lockout
LOCKOUT_CAP_S = 3600          # never longer than 1 h

# (scope, key) -> timestamps of recent attempts, oldest first
_attempts: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def _prune(events: deque[float], window_s: int, now: float) -> None:
    cutoff = now - window_s
    while events and events[0] < cutoff:
        events.popleft()


def register_attempt(scope: str, key: str, limit: int, window_s: int, *, now: float | None = None) -> tuple[bool, int]:
    """Count one attempt.

    Returns ``(allowed, retry_after_seconds)``. ``allowed=False`` means the
    window is already at/over ``limit`` (the attempt is NOT recorded — hammering
    cannot extend the penalty indefinitely, and the window ages out naturally).
    """
    now = time.time() if now is None else now
    events = _attempts[(scope, key)]
    _prune(events, window_s, now)
    if len(events) >= limit:
        retry_after = max(1, int(events[0] + window_s - now)) if events else window_s
        return False, retry_after
    events.append(now)
    return True, 0


def count_attempts(scope: str, key: str, window_s: int, *, now: float | None = None) -> int:
    now = time.time() if now is None else now
    events = _attempts[(scope, key)]
    _prune(events, window_s, now)
    return len(events)


def reset_attempts(scope: str, key: str) -> None:
    _attempts.pop((scope, key), None)


def reset_all() -> None:
    """Clear every counter (tests)."""
    _attempts.clear()


def lockout_until(failed_count: int, *, now: datetime | None = None) -> str | None:
    """Exponential backoff expiry for ``failed_count`` cumulative failures.

    Returns an ISO timestamp once the count reaches
    :data:`LOGIN_ACCOUNT_LIMIT`, else None. Delay: 5 min × 2^(over-limit),
    capped at 1 h.
    """
    if failed_count < LOGIN_ACCOUNT_LIMIT:
        return None
    over = failed_count - LOGIN_ACCOUNT_LIMIT
    delay = min(LOCKOUT_BASE_S * (2**over), LOCKOUT_CAP_S)
    now = now or datetime.now(timezone.utc)
    return (now + timedelta(seconds=delay)).isoformat()


def is_locked(locked_until: str | None, *, now: datetime | None = None) -> bool:
    """True while ``locked_until`` is in the future (ISO strings compare lexically)."""
    if not locked_until:
        return False
    now = now or datetime.now(timezone.utc)
    return locked_until > now.isoformat()


def locked_for_seconds(locked_until: str | None, *, now: datetime | None = None) -> int:
    if not locked_until or not is_locked(locked_until, now=now):
        return 0
    now = now or datetime.now(timezone.utc)
    until = datetime.fromisoformat(locked_until)
    return max(1, int((until - now).total_seconds()))
