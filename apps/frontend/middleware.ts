import { NextRequest, NextResponse } from 'next/server';

import { ACCESS_COOKIE, REFRESH_COOKIE, decideGate } from '@/lib/auth/gate';
import { verifyAccessJwt } from '@/lib/auth/jwt';

/**
 * Cookie-session gate + strict access rotation (auth plan §4.1, §4.3).
 *
 * Identity is verified **locally from the JWT** — no /auth/me proxy, so a
 * backend outage never spams the console and never blocks navigation.
 * On gated navigations (throttled by token age) the middleware calls the
 * backend's `POST /auth/rotate`: the old access token dies server-side the
 * instant the new Set-Cookie lands (strict rotation). Backend unreachable ⇒
 * fail open (the old token is still valid; data routes stay guarded).
 */

const BACKEND_ORIGIN = process.env.BACKEND_ORIGIN || 'http://127.0.0.1:8300';
const ROTATE_TIMEOUT_MS = 2000;

type RotateResult =
  { kind: 'ok'; setCookies: string[] } | { kind: 'unauthorized' } | { kind: 'error' };

async function renewSession(req: NextRequest, useRefresh = false): Promise<RotateResult> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ROTATE_TIMEOUT_MS);
  const endpoint = useRefresh ? '/api/v1/auth/refresh' : '/api/v1/auth/rotate';
  try {
    const res = await fetch(`${BACKEND_ORIGIN}${endpoint}`, {
      method: 'POST',
      headers: { cookie: req.headers.get('cookie') ?? '' },
      cache: 'no-store',
      signal: controller.signal,
    });
    if (res.ok) {
      const getSetCookie = (res.headers as Headers & { getSetCookie?: () => string[] })
        .getSetCookie;
      return { kind: 'ok', setCookies: getSetCookie ? getSetCookie.call(res.headers) : [] };
    }
    if (res.status === 401) return { kind: 'unauthorized' };
    return { kind: 'error' };
  } catch {
    return { kind: 'error' };
  } finally {
    clearTimeout(timer);
  }
}

export async function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;

  // Must mirror the backend's AUTH_ENABLED — a mismatch causes a
  // /login <-> / redirect loop (plan §12).
  const authEnabled = process.env.AUTH_ENABLED !== 'false';
  // Missing secret fails open (backend still guards every data route);
  // a WRONG secret verifies nothing ⇒ anonymous ⇒ /login (misconfiguration).
  const secret = process.env.AUTH_JWT_SECRET || '';

  const claims = await verifyAccessJwt(req.cookies.get(ACCESS_COOKIE)?.value, secret);

  const decision = decideGate({
    path: pathname,
    next: `${pathname}${req.nextUrl.search}`,
    authEnabled,
    claims,
    hasRefresh: req.cookies.has(REFRESH_COOKIE),
    nowS: Math.floor(Date.now() / 1000),
  });

  const redirect = (to: string): NextResponse => {
    const url = req.nextUrl.clone();
    url.pathname = '/login';
    url.search = '';
    url.searchParams.set('next', to);
    return NextResponse.redirect(url);
  };

  if (decision.action === 'redirect-login') return redirect(decision.to);
  if (!decision.renew) return NextResponse.next();

  const renewed = await renewSession(req, decision.useRefresh);

  if (renewed.kind === 'ok') {
    const response = NextResponse.next();
    for (const cookie of renewed.setCookies) response.headers.append('Set-Cookie', cookie);
    return response;
  }

  if (renewed.kind === 'unauthorized' || (decision.useRefresh && renewed.kind === 'error')) {
    return redirect(`${pathname}${req.nextUrl.search}`);
  }

  // fail open: backend down / 5xx / 429 — the presented token is still
  // valid, and pages will 401 themselves if the session is truly gone.
  return NextResponse.next();
}

export const config = {
  // Skip static assets; everything else (pages) runs the session gate.
  matcher: ['/((?!_next/static|_next/image|favicon\\.ico|api).*)'],
};
