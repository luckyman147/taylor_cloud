import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { useGitHubSettings } from '@/components/settings/github/use-github-settings';
import * as mcpApi from '@/lib/api/mcp';

describe('useGitHubSettings', () => {
  const mockStatus: mcpApi.GitHubStatusResponse = {
    installed: true,
    authenticated: true,
    user: 'octocat',
    message: 'Connected',
  };
  const mockConfig: mcpApi.GitHubConfig = {
    client_id: 'test-id',
    has_client_secret: true,
  };

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(mcpApi, 'fetchGitHubStatus').mockResolvedValue(mockStatus);
    vi.spyOn(mcpApi, 'fetchGitHubConfig').mockResolvedValue(mockConfig);
  });

  it('loads status and config on mount', async () => {
    const { result } = renderHook(() => useGitHubSettings());

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.status).toEqual(mockStatus);
    expect(result.current.clientId).toBe('test-id');
    expect(result.current.hasClientSecret).toBe(true);
  });

  it('connects with Personal Access Token', async () => {
    const callbackSpy = vi.spyOn(mcpApi, 'githubCallback').mockResolvedValue({
      authenticated: true,
      user: 'octocat',
      message: 'Authenticated',
    });

    const { result } = renderHook(() => useGitHubSettings());
    await waitFor(() => expect(result.current.loading).toBe(false));

    act(() => {
      result.current.setPatToken('ghp_test123');
    });

    await act(async () => {
      await result.current.connectWithPat();
    });

    expect(callbackSpy).toHaveBeenCalledWith(undefined, 'ghp_test123', undefined);
    expect(result.current.patToken).toBe('');
  });

  it('disconnects active GitHub session', async () => {
    const disconnectSpy = vi.spyOn(mcpApi, 'disconnectGitHub').mockResolvedValue();
    const { result } = renderHook(() => useGitHubSettings());
    await waitFor(() => expect(result.current.loading).toBe(false));

    await act(async () => {
      await result.current.disconnect();
    });

    expect(disconnectSpy).toHaveBeenCalled();
  });

  it('saves OAuth application configuration', async () => {
    const updateSpy = vi.spyOn(mcpApi, 'updateGitHubConfig').mockResolvedValue({
      client_id: 'new-id',
      has_client_secret: true,
    });

    const { result } = renderHook(() => useGitHubSettings());
    await waitFor(() => expect(result.current.loading).toBe(false));

    act(() => {
      result.current.setClientId('new-id');
      result.current.setClientSecret('new-secret');
    });

    await act(async () => {
      await result.current.saveOAuthConfig();
    });

    expect(updateSpy).toHaveBeenCalledWith({
      client_id: 'new-id',
      client_secret: 'new-secret',
    });
    expect(result.current.clientSecret).toBe('');
  });
});
