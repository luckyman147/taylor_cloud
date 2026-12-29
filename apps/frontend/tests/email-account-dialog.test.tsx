import { render, screen, fireEvent } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { EmailAccountDialog } from '@/components/settings/email/email-account-dialog';

vi.mock('@/lib/i18n', () => ({
  useTranslations: () => ({
    t: (key: string) => key,
  }),
}));

describe('EmailAccountDialog', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders dialog with padding and form controls when open', () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const onOpenChange = vi.fn();

    const { container } = render(
      <EmailAccountDialog
        open={true}
        onOpenChange={onOpenChange}
        account={null}
        onSave={onSave}
      />
    );

    expect(screen.getByText('Add Email Account')).toBeInTheDocument();
    expect(screen.getByText('SMTP Type / Provider')).toBeInTheDocument();
    expect(screen.getByText('Receipt / Sender Name')).toBeInTheDocument();
    expect(screen.getByText('Email Address')).toBeInTheDocument();

    const dialogContent = screen.getByRole('dialog');
    expect(dialogContent).toHaveClass('p-6');
  });

  it('calls onSave on form submission', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const onOpenChange = vi.fn();

    render(
      <EmailAccountDialog
        open={true}
        onOpenChange={onOpenChange}
        account={null}
        onSave={onSave}
      />
    );

    const emailInput = screen.getByPlaceholderText('name@outlook.com');
    fireEvent.change(emailInput, { target: { value: 'user@outlook.com' } });

    const submitBtn = screen.getByRole('button', { name: 'Save Account' });
    fireEvent.click(submitBtn);

    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ email: 'user@outlook.com' })
    );
  });
});
