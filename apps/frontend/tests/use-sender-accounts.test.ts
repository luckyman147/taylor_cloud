import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as api from '@/lib/api/email/accounts';
import { useSenderAccounts } from '@/components/common/sender/use-sender-accounts';
import type { EmailAccount } from '@/lib/api/email/types';

describe('useSenderAccounts', () => {
  const mockAccounts: EmailAccount[] = [
    {
      account_id: 'acc-1',
      provider: 'smtp',
      email: 'secondary@custom.com',
      display_name: 'Secondary',
      is_default: false,
      smtp_port: 587,
      use_tls: true,
      has_password: true,
      has_oauth: false,
      created_at: '2026-10-09T00:00:00Z',
      updated_at: '2026-10-09T00:00:00Z',
    },
    {
      account_id: 'acc-2',
      provider: 'outlook',
      email: 'primary@outlook.com',
      display_name: 'Primary Outlook',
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

  it('auto-selects the default account on mount', async () => {
    vi.spyOn(api, 'fetchEmailAccounts').mockResolvedValue(mockAccounts);
    const { result } = renderHook(() => useSenderAccounts());

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.selectedAccountId).toBe('acc-2');
    expect(result.current.selectedAccount?.email).toBe('primary@outlook.com');
  });

  it('allows manually switching accounts', async () => {
    vi.spyOn(api, 'fetchEmailAccounts').mockResolvedValue(mockAccounts);
    const { result } = renderHook(() => useSenderAccounts());

    await waitFor(() => expect(result.current.isLoading).toBe(false));
    act(() => {
      result.current.setSelectedAccountId('acc-1');
    });

    expect(result.current.selectedAccountId).toBe('acc-1');
    expect(result.current.selectedAccount?.email).toBe('secondary@custom.com');
  });
});
