'use client';

import { useEffect, useState } from 'react';
import { API_BASE } from '@/lib/api/client';

export type SessionUser = {
  user_id: string;
  username: string;
  email: string;
  role: string;
  status: string;
  totp_enabled: boolean;
  is_completed: boolean;
  has_password?: boolean;
};

export type SessionInfo = {
  auth_enabled: boolean;
  google_enabled: boolean;
  github_enabled?: boolean;
  linkedin_enabled?: boolean;
  user: SessionUser | null;
  has_resume: boolean;
};

const ANONYMOUS: SessionInfo = {
  auth_enabled: false,
  google_enabled: false,
  user: null,
  has_resume: false,
};

let sessionPromise: Promise<SessionInfo> | null = null;
const listeners = new Set<() => void>();

async function requestSession(): Promise<SessionInfo> {
  const res = await fetch(`${API_BASE}/auth/me`, { credentials: 'include', cache: 'no-store' });
  if (res.ok) return (await res.json()) as SessionInfo;
  if (res.status === 401) {
    try {
      const refreshRes = await fetch(`${API_BASE}/auth/refresh`, { method: 'POST', credentials: 'include' });
      if (refreshRes.ok) {
        const retry = await fetch(`${API_BASE}/auth/me`, { credentials: 'include', cache: 'no-store' });
        if (retry.ok) return (await retry.json()) as SessionInfo;
      }
    } catch { /* refresh error */ }
  }
  return ANONYMOUS;
}

export function fetchSession(): Promise<SessionInfo> {
  if (!sessionPromise) {
    const p = requestSession().catch(() => {
      if (sessionPromise === p) sessionPromise = null;
      return ANONYMOUS;
    });
    sessionPromise = p;
  }
  return sessionPromise;
}

export function resetSessionCache(): void {
  sessionPromise = null;
  for (const notify of [...listeners]) notify();
}

export function markSessionCompleted(): void {
  if (!sessionPromise) return;
  sessionPromise = sessionPromise.then((info) =>
    info.user ? { ...info, user: { ...info.user, is_completed: true } } : info
  );
  for (const notify of [...listeners]) notify();
}

export function useSession(): SessionInfo | null {
  const [session, setSession] = useState<SessionInfo | null>(null);
  useEffect(() => {
    let alive = true;
    const load = () => { fetchSession().then((info) => { if (alive) setSession(info); }); };
    load();
    listeners.add(load);
    return () => { alive = false; listeners.delete(load); };
  }, []);
  return session;
}

export function safeNextPath(search: string): string {
  const next = new URLSearchParams(search).get('next');
  if (next && next.startsWith('/') && !next.startsWith('//')) return next;
  return '/dashboard';
}
