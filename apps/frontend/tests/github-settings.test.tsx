import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import React from 'react';
import { GitHubConnectionCard } from '@/components/settings/github/cards/github-connection-card';
import { GitHubSettings } from '@/components/settings/github/github-settings';
import * as hook from '@/components/settings/github/use-github-settings';

vi.mock('@/lib/i18n', () => ({
  useTranslations: () => ({
    t: (k: string, p?: Record<string, string>) => (p?.user ? `${k}:${p.user}` : k),
  }),
}));

describe('GitHub Settings', () => {
  it('renders connected state in GitHubConnectionCard', () => {
    const onDisconnect = vi.fn();
    render(
      <GitHubConnectionCard
        status={{ authenticated: true, user: 'octocat', installed: true, message: 'ok' }}
        loading={false}
        connecting={false}
        disconnecting={false}
        patToken=""
        hasClientId={true}
        onPatChange={vi.fn()}
        onConnectOAuth={vi.fn()}
        onConnectPat={vi.fn()}
        onDisconnect={onDisconnect}
      />
    );

    expect(screen.getByText(/octocat/)).toBeDefined();
    const disconnectBtn = screen.getByText('settings.github.disconnect');
    fireEvent.click(disconnectBtn);
    expect(onDisconnect).toHaveBeenCalled();
  });

  it('renders disconnected state with general OAuth button and PAT input', () => {
    const onPatChange = vi.fn();
    const onConnectPat = vi.fn();
    const onConnectOAuth = vi.fn();
    render(
      <GitHubConnectionCard
        status={{ authenticated: false, user: null, installed: false, message: 'no' }}
        loading={false}
        connecting={false}
        disconnecting={false}
        patToken="ghp_test"
        hasClientId={true}
        onPatChange={onPatChange}
        onConnectOAuth={onConnectOAuth}
        onConnectPat={onConnectPat}
        onDisconnect={vi.fn()}
      />
    );

    const oauthBtn = screen.getByText('settings.github.connectOAuth');
    fireEvent.click(oauthBtn);
    expect(onConnectOAuth).toHaveBeenCalled();

    const input = screen.getByPlaceholderText('settings.github.patPlaceholder');
    fireEvent.change(input, { target: { value: 'token123' } });
    expect(onPatChange).toHaveBeenCalledWith('token123');

    const patBtn = screen.getByText('settings.github.connectPat');
    fireEvent.click(patBtn);
    expect(onConnectPat).toHaveBeenCalled();
  });

  it('renders GitHubSettings without custom OAuth App form', () => {
    vi.spyOn(hook, 'useGitHubSettings').mockReturnValue({
      status: { authenticated: false, user: null, installed: false, message: 'no' },
      loading: false,
      connecting: false,
      disconnecting: false,
      savingConfig: false,
      error: null,
      success: null,
      patToken: '',
      clientId: 'Ov23liazwhq6jtQYIUI0',
      clientSecret: '',
      hasClientSecret: true,
      callbackUrl: 'http://localhost:3000/settings',
      setPatToken: vi.fn(),
      setClientId: vi.fn(),
      setClientSecret: vi.fn(),
      connectWithOAuth: vi.fn(),
      connectWithPat: vi.fn(),
      disconnect: vi.fn(),
      saveOAuthConfig: vi.fn(),
      copyCallbackUrl: vi.fn(),
    });

    render(<GitHubSettings />);
    expect(screen.getByText('settings.github.title')).toBeInTheDocument();
    expect(screen.getByText('settings.github.connectOAuth')).toBeInTheDocument();
    expect(screen.queryByText('settings.github.oauthAppTitle')).not.toBeInTheDocument();
  });
});
