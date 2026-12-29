// @vitest-environment node
/**
 * Access-token verification (auth plan §4.1) — the middleware's whole gate.
 *
 * Tokens are signed here with node:crypto (a DIFFERENT implementation than
 * the lib's Web Crypto), so a cross-implementation handshake is exercised.
 */
import { createHmac } from 'node:crypto';

import { describe, expect, it } from 'vitest';

import { verifyAccessJwt } from '@/lib/auth/jwt';

const SECRET = 'frontend-test-secret-0123456789abcdef0123456789abcdef';

function b64url(input: Buffer | string): string {
  return Buffer.from(input)
    .toString('base64')
    .replace(/=+$/g, '')
    .replace(/\+/g, '-')
    .replace(/\//g, '_');
}

function sign(claims: Record<string, unknown>, secret: string = SECRET, alg = 'HS256'): string {
  const header = b64url(JSON.stringify({ alg, typ: 'JWT' }));
  const payload = b64url(JSON.stringify(claims));
  const sig = b64url(createHmac('sha256', secret).update(`${header}.${payload}`).digest());
  return `${header}.${payload}.${sig}`;
}

function claims(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  const now = Math.floor(Date.now() / 1000);
  return {
    sub: 'u1',
    sid: 's1',
    two_fa: true,
    jti: 'abc123',
    iat: now,
    exp: now + 900,
    ...overrides,
  };
}

describe('verifyAccessJwt', () => {
  it('accepts a valid HS256 token and returns normalized claims', async () => {
    const result = await verifyAccessJwt(sign(claims()), SECRET);
    expect(result).not.toBeNull();
    expect(result!.sub).toBe('u1');
    expect(result!.sid).toBe('s1');
    expect(result!.two_fa).toBe(true);
    expect(result!.exp).toBeGreaterThan(Math.floor(Date.now() / 1000));
  });

  it('normalizes a missing two_fa claim to false', async () => {
    const noFlag = claims();
    delete noFlag.two_fa;
    const result = await verifyAccessJwt(sign(noFlag), SECRET);
    expect(result!.two_fa).toBe(false);
  });

  it('rejects a tampered payload', async () => {
    const token = sign(claims({ two_fa: false }));
    const [h, , s] = token.split('.');
    const forgedPayload = b64url(
      JSON.stringify({ ...claims(), two_fa: false, sub: 'someone-else' })
    );
    const forged = `${h}.${forgedPayload}.${s}`;
    expect(await verifyAccessJwt(forged, SECRET)).toBeNull();
  });

  it('rejects a wrong secret', async () => {
    expect(await verifyAccessJwt(sign(claims()), SECRET + '-other')).toBeNull();
  });

  it('rejects an expired token beyond the leeway', async () => {
    const now = Math.floor(Date.now() / 1000);
    const expired = sign(claims({ iat: now - 700, exp: now - 600 }));
    expect(await verifyAccessJwt(expired, SECRET)).toBeNull();
  });

  it('rejects alg=none', async () => {
    const header = b64url(JSON.stringify({ alg: 'none', typ: 'JWT' }));
    const payload = b64url(JSON.stringify(claims()));
    expect(await verifyAccessJwt(`${header}.${payload}.`, SECRET)).toBeNull();
  });

  it('rejects missing required claims', async () => {
    const noSid = claims();
    delete noSid.sid;
    expect(await verifyAccessJwt(sign(noSid), SECRET)).toBeNull();
    const noExp = claims();
    delete noExp.exp;
    expect(await verifyAccessJwt(sign(noExp), SECRET)).toBeNull();
  });

  it('fails closed on empty token / empty secret / garbage', async () => {
    expect(await verifyAccessJwt('', SECRET)).toBeNull();
    expect(await verifyAccessJwt(null, SECRET)).toBeNull();
    expect(await verifyAccessJwt(sign(claims()), '')).toBeNull();
    expect(await verifyAccessJwt('not.a.jwt', SECRET)).toBeNull();
    expect(await verifyAccessJwt('a.b.c', SECRET)).toBeNull();
  });
});
