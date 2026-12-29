import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fetchSession, markSessionCompleted, resetSessionCache } from '@/lib/auth/session';

const ANON_BODY = JSON.stringify({ auth_enabled: true, google_enabled: false, user: null, has_resume: false });
const USER_BODY = JSON.stringify({
  auth_enabled: true,
  google_enabled: false,
  has_resume: false,
  user: { user_id: 'u1', username: 'owner', email: 'owner@localhost', role: 'owner', status: 'active', totp_enabled: true, is_completed: false },
});

describe('session cache', () => {
  beforeEach(() => {
    resetSessionCache();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    resetSessionCache();
  });

  it('memoizes a successful fetch (single request for concurrent readers)', async () => {
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(new Response(ANON_BODY, { status: 200 }));

    const [a, b] = await Promise.all([fetchSession(), fetchSession()]);

    expect(spy).toHaveBeenCalledTimes(1);
    expect(a.user).toBeNull();
    expect(b).toEqual(a);
  });

  it('does NOT memoize a failed fetch — the next reader retries', async () => {
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockRejectedValueOnce(new Error('backend down'))
      .mockResolvedValueOnce(new Response(USER_BODY, { status: 200 }));

    const first = await fetchSession();
    expect(first.user).toBeNull(); // graceful anonymous snapshot

    const second = await fetchSession();
    expect(spy).toHaveBeenCalledTimes(2); // retried, not pinned to the failure
    expect(second.user?.username).toBe('owner');
  });

  it('resetSessionCache invalidates the memoized promise', async () => {
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(new Response(USER_BODY, { status: 200 }));

    await fetchSession();
    await fetchSession();
    expect(spy).toHaveBeenCalledTimes(1);

    resetSessionCache();
    await fetchSession();
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it('markSessionCompleted patches the cached snapshot without refetching', async () => {
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValue(new Response(USER_BODY, { status: 200 }));

    const before = await fetchSession();
    expect(before.user?.is_completed).toBe(false);

    markSessionCompleted();

    const after = await fetchSession();
    expect(after.user?.is_completed).toBe(true);
    expect(spy).toHaveBeenCalledTimes(1); // no refetch — the patch is in place
  });

  it('attempts session refresh on 401 and retries', async () => {
    const spy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response(null, { status: 401 }))
      .mockResolvedValueOnce(new Response('{}', { status: 200 }))
      .mockResolvedValueOnce(new Response(USER_BODY, { status: 200 }));

    const res = await fetchSession();
    expect(res.user?.username).toBe('owner');
    expect(spy).toHaveBeenCalledTimes(3);
  });
});
