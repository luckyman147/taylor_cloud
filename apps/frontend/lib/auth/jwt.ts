/**
 * HS256 access-token verification for the middleware gate (auth plan §4.1).
 *
 * Web Crypto only — no dependencies, runs in Node and Edge runtimes. The
 * backend signs with pyjwt; this is the other half of that handshake. The
 * secret (`AUTH_JWT_SECRET`) must be byte-identical to the backend's.
 */

export interface AccessClaims {
  sub: string;
  sid: string;
  two_fa: boolean;
  iat: number;
  exp: number;
}

const encoder = new TextEncoder();

function b64urlToBytes(part: string): Uint8Array<ArrayBuffer> {
  const pad = '='.repeat((4 - (part.length % 4)) % 4);
  const b64 = (part + pad).replace(/-/g, '+').replace(/_/g, '/');
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/**
 * Verify signature + expiry. Returns the claims, or null for
 * forged/tampered/expired/alg-confused/empty input (fail-closed).
 */
export async function verifyAccessJwt(
  token: string | null | undefined,
  secret: string | null | undefined,
  leewayS = 5
): Promise<AccessClaims | null> {
  if (!token || !secret) return null;
  const parts = token.split('.');
  if (parts.length !== 3) return null;
  const [headerPart, payloadPart, sigPart] = parts;

  try {
    const header = JSON.parse(new TextDecoder().decode(b64urlToBytes(headerPart)));
    // Algorithm-confusion guard: only HS256 ever verifies.
    if (header.alg !== 'HS256') return null;

    const key = await crypto.subtle.importKey(
      'raw',
      encoder.encode(secret),
      { name: 'HMAC', hash: 'SHA-256' },
      false,
      ['verify']
    );
    const signature = b64urlToBytes(sigPart);
    const signedData = encoder.encode(`${headerPart}.${payloadPart}`);
    const valid = await crypto.subtle.verify('HMAC', key, signature, signedData);
    if (!valid) return null;

    const claims = JSON.parse(new TextDecoder().decode(b64urlToBytes(payloadPart)));
    if (typeof claims.sub !== 'string' || typeof claims.sid !== 'string') return null;
    if (typeof claims.iat !== 'number' || typeof claims.exp !== 'number') return null;
    const nowS = Math.floor(Date.now() / 1000);
    if (claims.exp + leewayS < nowS) return null;

    return {
      sub: claims.sub,
      sid: claims.sid,
      two_fa: claims.two_fa === true,
      iat: claims.iat,
      exp: claims.exp,
    };
  } catch {
    return null;
  }
}
