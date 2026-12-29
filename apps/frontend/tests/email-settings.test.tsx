import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { EmailSettings } from '@/components/settings/email-settings';

vi.mock('@/lib/i18n', () => ({
  useTranslations: () => ({
    t: (key: string) => key,
  }),
}));

vi.mock('@/components/settings/email/email-accounts-section', () => ({
  EmailAccountsSection: () => <div data-testid="email-accounts-section">Accounts</div>,
}));

describe('EmailSettings', () => {
  it('renders EmailAccountsSection without legacy SMTP form', () => {
    render(<EmailSettings />);
    expect(screen.getByTestId('email-accounts-section')).toBeInTheDocument();
    expect(screen.queryByText('settings.email.description')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('settings.email.smtpHost')).not.toBeInTheDocument();
  });
});
