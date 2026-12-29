/**
 * Gate decision matrix (auth plan §4.3) — must fail when any branch breaks.
 */
import { describe, expect, it } from 'vitest';

import type { AccessClaims } from '@/lib/auth/jwt';
import { ROTATE_MIN_AGE_S, decideGate } from '@/lib/auth/gate';

const NOW = 1_800_000_000;

function fullClaims(ageS = 0, overrides: Partial<AccessClaims> = {}): AccessClaims {
  return {
    sub: 'u1',
    sid: 's1',
    two_fa: true,
    iat: NOW - ageS,
    exp: NOW - ageS + 900,
    ...overrides,
  };
}

function input(overrides: Partial<Parameters<typeof decideGate>[0]> = {}) {
  return {
    path: '/dashboard',
    next: '/dashboard',
    authEnabled: true,
    claims: null,
    hasRefresh: false,
    nowS: NOW,
    ...overrides,
  };
}

describe('decideGate', () => {
  it('never gates when auth is disabled', () => {
    for (const path of ['/', '/dashboard', '/login', '/jobs']) {
      expect(decideGate(input({ path, authEnabled: false }))).toEqual({
        action: 'allow',
        renew: false,
      });
    }
  });

  it('passes print renders and static assets through', () => {
    expect(decideGate(input({ path: '/print/resume', claims: null }))).toEqual({
      action: 'allow',
      renew: false,
    });
    expect(decideGate(input({ path: '/logo.png', claims: null }))).toEqual({
      action: 'allow',
      renew: false,
    });
  });

  it('redirects anonymous users off protected pages', () => {
    const decision = decideGate(input({ path: '/dashboard', next: '/dashboard?tab=2' }));
    expect(decision).toEqual({ action: 'redirect-login', to: '/dashboard?tab=2' });
  });

  it('keeps auth pages open for anonymous users', () => {
    for (const path of ['/login', '/register', '/2fa']) {
      expect(decideGate(input({ path }))).toEqual({ action: 'allow', renew: false });
    }
  });

  it('keeps the landing page public for anonymous users', () => {
    expect(decideGate(input({ path: '/', next: '/' }))).toEqual({
      action: 'allow',
      renew: false,
    });
  });

  it('still renews a full session on the landing page', () => {
    const decision = decideGate(
      input({ path: '/', next: '/', claims: fullClaims(ROTATE_MIN_AGE_S), hasRefresh: true })
    );
    expect(decision).toEqual({ action: 'allow', renew: true });
  });

  it('treats partial (2FA-pending) sessions as anonymous', () => {
    const decision = decideGate(
      input({
        path: '/jobs',
        next: '/jobs',
        claims: fullClaims(0, { two_fa: false }),
        hasRefresh: false,
      })
    );
    expect(decision).toEqual({ action: 'redirect-login', to: '/jobs' });
  });

  it('allows full sessions without renewing a fresh token', () => {
    const decision = decideGate(
      input({ path: '/dashboard', claims: fullClaims(10), hasRefresh: true })
    );
    expect(decision).toEqual({ action: 'allow', renew: false });
  });

  it('renews only once the token is old enough', () => {
    const justUnder = decideGate(
      input({
        path: '/dashboard',
        claims: fullClaims(ROTATE_MIN_AGE_S - 1),
        hasRefresh: true,
      })
    );
    expect(justUnder).toEqual({ action: 'allow', renew: false });

    const due = decideGate(
      input({ path: '/dashboard', claims: fullClaims(ROTATE_MIN_AGE_S), hasRefresh: true })
    );
    expect(due).toEqual({ action: 'allow', renew: true });
  });

  it('never renews (or trusts) a token without the refresh cookie', () => {
    // A bare access token must not be able to renew itself — theft can't
    // extend beyond exp.
    const decision = decideGate(
      input({ path: '/dashboard', claims: fullClaims(600), hasRefresh: false })
    );
    expect(decision).toEqual({ action: 'redirect-login', to: '/dashboard' });
  });

  it('passes a full session through auth pages (login self-redirects)', () => {
    const decision = decideGate(
      input({ path: '/login', claims: fullClaims(600), hasRefresh: true })
    );
    expect(decision.action).toBe('allow');
  });

  it('triggers renew with useRefresh when access token is expired but refresh cookie is present', () => {
    const decision = decideGate(
      input({ path: '/dashboard', claims: null, hasRefresh: true })
    );
    expect(decision).toEqual({ action: 'allow', renew: true, useRefresh: true });
  });
});
