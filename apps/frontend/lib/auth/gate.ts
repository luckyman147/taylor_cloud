/**
 * Navigation gate decisions (auth plan §4.3) — pure, so the middleware
 * stays a thin shell and every branch is unit-testable.
 *
 * Identity comes ONLY from the local JWT check (no backend fetch):
 * - full session  ⇒ allow; renew (rotate) once per ROTATE_MIN_AGE_S
 * - partial (2FA pending) or anonymous ⇒ auth pages open, else /login
 */

import type { AccessClaims } from '@/lib/auth/jwt';

export const ACCESS_COOKIE = 'rm_at';
export const REFRESH_COOKIE = 'rm_rt';

export const AUTH_PAGES = ['/login', '/register', '/2fa', '/verify-email'];

/** Marketing routes anyone may read — the landing page is the app's entry
 *  point, so anonymous visitors must not be bounced to /login. */
export const PUBLIC_PATHS = ['/'];

/** Minimum age (seconds) of the current token before middleware rotates it.
 *  Throttles prefetch/navigation storms so parallel requests don't race. */
export const ROTATE_MIN_AGE_S = 45;

export interface GateInput {
  /** Pathname of the request. */
  path: string;
  /** Pathname + search, preserved for the login redirect's `next` param. */
  next: string;
  /** Frontend env flag — must mirror the backend's AUTH_ENABLED. */
  authEnabled: boolean;
  /** Verified access claims, or null (anonymous / invalid / partial). */
  claims: AccessClaims | null;
  /** Presence of the rm_rt cookie — full sessions only, and a bare access
   *  token must never be able to renew itself. */
  hasRefresh: boolean;
  /** Epoch seconds (injectable for tests). */
  nowS: number;
}

export type GateDecision =
  | { action: 'allow'; renew: boolean; useRefresh?: boolean }
  | { action: 'redirect-login'; to: string };

export function decideGate(input: GateInput): GateDecision {
  const { path, next, authEnabled, claims, hasRefresh, nowS } = input;

  if (!authEnabled) return { action: 'allow', renew: false };

  // Cookie-less headless print renders + static assets are never gated.
  if (path.startsWith('/print')) return { action: 'allow', renew: false };
  if (/\.[a-z0-9]+$/i.test(path)) return { action: 'allow', renew: false };

  const fullSession = claims !== null && claims.two_fa && hasRefresh;
  if (fullSession) {
    const age = nowS - claims.iat;
    return { action: 'allow', renew: age >= ROTATE_MIN_AGE_S };
  }

  // Access token expired, but valid refresh cookie present — renew via refresh.
  if (claims === null && hasRefresh && !AUTH_PAGES.includes(path) && !PUBLIC_PATHS.includes(path)) {
    return { action: 'allow', renew: true, useRefresh: true };
  }

  if (AUTH_PAGES.includes(path)) return { action: 'allow', renew: false };

  // Public marketing routes (landing page) stay readable anonymously.
  if (PUBLIC_PATHS.includes(path)) return { action: 'allow', renew: false };

  return { action: 'redirect-login', to: next };
}
