/**
 * Last-used login method, written by the backend as the readable
 * `rm_last_login` cookie on every full-session success (password, Google,
 * GitHub, LinkedIn). Survives logout on purpose — it only drives the
 * "Last used" tag on the login page, never any auth decision.
 */

export const LAST_LOGIN_COOKIE = 'rm_last_login';

export type LoginMethod = 'password' | 'google' | 'github' | 'linkedin';

export function getLastLoginMethod(): LoginMethod | null {
  if (typeof document === 'undefined') return null;
  const match = document.cookie
    .split(';')
    .map((part) => part.trim())
    .find((part) => part.startsWith(`${LAST_LOGIN_COOKIE}=`));
  if (!match) return null;
  const value = decodeURIComponent(match.slice(LAST_LOGIN_COOKIE.length + 1));
  return value === 'password' || value === 'google' || value === 'github' || value === 'linkedin'
    ? value
    : null;
}
