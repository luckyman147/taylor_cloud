import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  fetchEmailAccounts,
  createEmailAccount,
  updateEmailAccount,
  deleteEmailAccount,
  setDefaultEmailAccount,
  testEmailAccount,
} from '@/lib/api/email/accounts';

describe('email accounts API client', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const lastCall = () => {
    const [url, options] = fetchMock.mock.calls.at(-1)!;
    return { url: String(url), options: options as RequestInit };
  };

  it('fetchEmailAccounts GETs /email/accounts', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify([]), { status: 200 }));
    const accounts = await fetchEmailAccounts();
    const { url } = lastCall();
    expect(url).toContain('/email/accounts');
    expect(accounts).toEqual([]);
  });

  it('createEmailAccount POSTs payload to /email/accounts', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ account_id: 'acc-1' }), { status: 201 }));
    await createEmailAccount({
      provider: 'outlook',
      email: 'user@outlook.com',
      password: 'secret-password',
      is_default: true,
    });
    const { url, options } = lastCall();
    expect(url).toContain('/email/accounts');
    expect(options.method).toBe('POST');
    expect(JSON.parse(String(options.body))).toEqual({
      provider: 'outlook',
      email: 'user@outlook.com',
      password: 'secret-password',
      is_default: true,
    });
  });

  it('updateEmailAccount PUTs payload to /email/accounts/:id', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ account_id: 'acc-1' }), { status: 200 }));
    await updateEmailAccount('acc-1', { display_name: 'Work' });
    const { url, options } = lastCall();
    expect(url).toContain('/email/accounts/acc-1');
    expect(options.method).toBe('PUT');
  });

  it('deleteEmailAccount DELETEs /email/accounts/:id', async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await deleteEmailAccount('acc-1');
    const { url, options } = lastCall();
    expect(url).toContain('/email/accounts/acc-1');
    expect(options.method).toBe('DELETE');
  });

  it('setDefaultEmailAccount POSTs to /email/accounts/:id/default', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ account_id: 'acc-1', is_default: true }), { status: 200 }));
    await setDefaultEmailAccount('acc-1');
    const { url, options } = lastCall();
    expect(url).toContain('/email/accounts/acc-1/default');
    expect(options.method).toBe('POST');
  });

  it('testEmailAccount POSTs to /email/accounts/:id/test', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ status: 'ok' }), { status: 200 }));
    const res = await testEmailAccount('acc-1');
    const { url, options } = lastCall();
    expect(url).toContain('/email/accounts/acc-1/test');
    expect(options.method).toBe('POST');
    expect(res.status).toBe('ok');
  });
});
