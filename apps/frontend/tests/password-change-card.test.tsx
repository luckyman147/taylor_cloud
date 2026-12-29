import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { PasswordChangeCard } from '@/components/settings/security/password-change-card';

vi.mock('@/lib/i18n', () => ({
  useTranslations: () => ({
    t: (key: string) => key,
  }),
}));

describe('PasswordChangeCard', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders Set Password mode when user has no password', () => {
    render(<PasswordChangeCard hasPassword={false} totpEnabled={false} onSuccess={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Set Password' })).toBeInTheDocument();
    expect(screen.queryByLabelText(/Current Password/i)).not.toBeInTheDocument();
  });

  it('renders Change Password mode with Current Password when user has a password', () => {
    render(<PasswordChangeCard hasPassword={true} totpEnabled={false} onSuccess={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Change Password' })).toBeInTheDocument();
    expect(screen.getByLabelText(/Current Password/i)).toBeInTheDocument();
  });
});
