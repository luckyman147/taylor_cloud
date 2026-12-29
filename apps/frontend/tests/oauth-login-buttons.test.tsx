import { render, screen, fireEvent } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { OAuthLoginButtons } from '@/components/auth/oauth-login-buttons';

vi.mock('@/lib/i18n', () => ({
  useTranslations: () => ({
    t: (key: string) => {
      const map: Record<string, string> = {
        'auth.login.continueWithGoogle': 'Continue with Google',
        'auth.login.continueWithGithub': 'Continue with GitHub',
        'auth.login.continueWithLinkedin': 'Continue with LinkedIn',
      };
      return map[key] || key;
    },
  }),
}));

describe('OAuthLoginButtons', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('renders Google, GitHub, and LinkedIn login buttons and responds to clicks', () => {
    const onGoogle = vi.fn();
    const onGitHub = vi.fn();
    const onLinkedIn = vi.fn();

    render(<OAuthLoginButtons onGoogle={onGoogle} onGitHub={onGitHub} onLinkedIn={onLinkedIn} />);

    const googleBtn = screen.getByRole('button', { name: /Continue with Google/i });
    const githubBtn = screen.getByRole('button', { name: /Continue with GitHub/i });
    const linkedinBtn = screen.getByRole('button', { name: /Continue with LinkedIn/i });

    expect(googleBtn).toBeInTheDocument();
    expect(githubBtn).toBeInTheDocument();
    expect(linkedinBtn).toBeInTheDocument();

    fireEvent.click(googleBtn);
    expect(onGoogle).toHaveBeenCalledTimes(1);

    fireEvent.click(githubBtn);
    expect(onGitHub).toHaveBeenCalledTimes(1);

    fireEvent.click(linkedinBtn);
    expect(onLinkedIn).toHaveBeenCalledTimes(1);
  });

  it('disables all buttons when disabled prop is true', () => {
    render(
      <OAuthLoginButtons
        disabled={true}
        onGoogle={vi.fn()}
        onGitHub={vi.fn()}
        onLinkedIn={vi.fn()}
      />
    );

    expect(screen.getByRole('button', { name: /Continue with Google/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Continue with GitHub/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Continue with LinkedIn/i })).toBeDisabled();
  });

  it('shows the last-used pill on the matching provider only', () => {
    render(
      <OAuthLoginButtons
        lastUsed="github"
        onGoogle={vi.fn()}
        onGitHub={vi.fn()}
        onLinkedIn={vi.fn()}
      />
    );

    const pill = screen.getByText('auth.login.lastUsed');
    expect(pill).toBeInTheDocument();
    const githubBtn = screen.getByRole('button', { name: /Continue with GitHub/i });
    expect(githubBtn).toContainElement(pill);
    const googleBtn = screen.getByRole('button', { name: /Continue with Google/i });
    expect(googleBtn).not.toContainElement(screen.queryByText('auth.login.lastUsed'));
  });
});
