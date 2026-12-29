import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SenderAccountSelector } from '@/components/common/sender/sender-account-selector';
import type { EmailAccount } from '@/lib/api/email/types';

vi.mock('@/lib/i18n', () => ({
  useTranslations: () => ({
    t: (key: string) => {
      const msgs: Record<string, string> = {
        'settings.emailAccounts.senderAccountLabel': 'Send From',
        'settings.emailAccounts.defaultBadge': 'Default',
      };
      return msgs[key] || key;
    },
  }),
}));

describe('SenderAccountSelector', () => {
  const accounts: EmailAccount[] = [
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
    {
      account_id: 'acc-2',
      provider: 'gmail',
      email: 'personal@gmail.com',
      display_name: 'Personal',
      is_default: false,
      smtp_port: 587,
      use_tls: true,
      has_password: true,
      has_oauth: false,
      created_at: '',
      updated_at: '',
    },
  ];

  it('renders dropdown options with labels', () => {
    const onChange = vi.fn();
    render(
      <SenderAccountSelector
        accounts={accounts}
        selectedAccountId="acc-1"
        onChange={onChange}
      />
    );

    const select = screen.getByLabelText('Send From');
    expect(select).toBeInTheDocument();
    expect(screen.getByText(/Work \(work@outlook.com\) — Default/)).toBeInTheDocument();
    expect(screen.getByText(/Personal \(personal@gmail.com\)/)).toBeInTheDocument();
  });

  it('calls onChange when user selects an option', () => {
    const onChange = vi.fn();
    render(
      <SenderAccountSelector
        accounts={accounts}
        selectedAccountId="acc-1"
        onChange={onChange}
      />
    );

    const select = screen.getByLabelText('Send From');
    fireEvent.change(select, { target: { value: 'acc-2' } });
    expect(onChange).toHaveBeenCalledWith('acc-2');
  });
});
