import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as api from '@/lib/api/email/accounts';
import { useEmailAccounts } from '@/components/settings/email/use-email-accounts';
import type { EmailAccount } from '@/lib/api/email/types';

describe('useEmailAccounts', () => {
  const mockAccounts: EmailAccount[] = [
    {
      account_id: 'acc-1',
      provider: 'outlook',
      email: 'work@outlook.com',
      display_name: 'Work',
      is_default: true,
      smtp_port: 587,
      use_tls: true,
      has_password: true,
      has_oauth: false,
      created_at: '2026-10-09T00:00:00Z',
      updated_at: '2026-10-09T00:00:00Z',
    },
  ];

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('loads accounts on mount', async () => {
    vi.spyOn(api, 'fetchEmailAccounts').mockResolvedValue(mockAccounts);
    const { result } = renderHook(() => useEmailAccounts());

    expect(result.current.isLoading).toBe(true);
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.accounts).toEqual(mockAccounts);
  });

  it('adds an account and refreshes list', async () => {
    vi.spyOn(api, 'fetchEmailAccounts').mockResolvedValue(mockAccounts);
    const createdAccount: EmailAccount = {
      ...mockAccounts[0],
      account_id: 'acc-2',
      email: 'new@outlook.com',
      is_default: false,
    };
    vi.spyOn(api, 'createEmailAccount').mockResolvedValue(createdAccount);

    const { result } = renderHook(() => useEmailAccounts());
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.addAccount({
        provider: 'outlook',
        email: 'new@outlook.com',
        password: 'pass',
      });
    });

    expect(result.current.accounts).toHaveLength(2);
    expect(result.current.accounts[1].account_id).toBe('acc-2');
  });

  it('removes an account', async () => {
    vi.spyOn(api, 'fetchEmailAccounts').mockResolvedValue(mockAccounts);
    vi.spyOn(api, 'deleteEmailAccount').mockResolvedValue();

    const { result } = renderHook(() => useEmailAccounts());
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await result.current.removeAccount('acc-1');
    });

    expect(result.current.accounts).toHaveLength(0);
  });
});
