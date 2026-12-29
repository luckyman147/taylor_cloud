import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EmailAccountsSection } from '@/components/settings/email/email-accounts-section';
import * as hook from '@/components/settings/email/use-email-accounts';
import type { EmailAccount } from '@/lib/api/email/types';

vi.mock('@/components/ui/toast', () => ({
  useToast: () => ({ showToast: vi.fn() }),
}));

vi.mock('@/lib/i18n', () => ({
  useTranslations: () => ({
    t: (key: string) => key,
  }),
}));

describe('EmailAccountsSection', () => {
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
      created_at: '',
      updated_at: '',
    },
  ];

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders account list with provider badge and default label', () => {
    vi.spyOn(hook, 'useEmailAccounts').mockReturnValue({
      accounts: mockAccounts,
      isLoading: false,
      error: null,
      refresh: vi.fn(),
      addAccount: vi.fn(),
      editAccount: vi.fn(),
      removeAccount: vi.fn(),
      makeDefault: vi.fn(),
      testConnection: vi.fn(),
    });

    render(<EmailAccountsSection />);
    expect(screen.getByText('Sender Email Accounts')).toBeInTheDocument();
    expect(screen.getByText('work@outlook.com')).toBeInTheDocument();
    expect(screen.getByText('Microsoft Outlook')).toBeInTheDocument();
    expect(screen.getByText('Default')).toBeInTheDocument();
  });
});
