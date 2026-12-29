'use client';

import { useState, useCallback, useEffect } from 'react';
import {
  fetchGitHubStatus,
  fetchGitHubAuthUrl,
  githubCallback,
  disconnectGitHub,
  type GitHubStatusResponse,
} from '@/lib/api/mcp';

export function useGitHubConnection() {
  const [status, setStatus] = useState<GitHubStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [connecting, setConnecting] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);
  const [connError, setConnError] = useState<string | null>(null);
  const [connSuccess, setConnSuccess] = useState<string | null>(null);
  const [patToken, setPatToken] = useState('');

  const loadStatus = useCallback(async () => {
    try {
      setLoading(true);
      setStatus(await fetchGitHubStatus());
    } catch (e) {
      setConnError(e instanceof Error ? e.message : 'Failed to load GitHub status');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStatus();
    if (typeof window === 'undefined') return;
    const params = new URLSearchParams(window.location.search);
    const code = params.get('code');
    if (!code) return;
    setConnecting(true);
    githubCallback(code, undefined, params.get('state') ?? undefined)
      .then(() => {
        setConnSuccess('Successfully connected GitHub account');
        window.history.replaceState({}, '', window.location.pathname + '?section=github');
        void loadStatus();
      })
      .catch((e) => setConnError(e instanceof Error ? e.message : 'OAuth failed'))
      .finally(() => setConnecting(false));
  }, [loadStatus]);

  const connectWithOAuth = async () => {
    setConnecting(true);
    setConnError(null);
    try {
      const res = await fetchGitHubAuthUrl();
      if (res.url) window.location.href = res.url;
      else setConnError(res.error || 'Failed to generate OAuth URL');
    } catch (e) {
      setConnError(e instanceof Error ? e.message : 'Failed to start OAuth');
    } finally {
      setConnecting(false);
    }
  };

  const connectWithPat = async () => {
    if (!patToken.trim()) return;
    setConnecting(true);
    setConnError(null);
    try {
      await githubCallback(undefined, patToken.trim(), undefined);
      setPatToken('');
      setConnSuccess('Connected with Personal Access Token');
      await loadStatus();
    } catch (e) {
      setConnError(e instanceof Error ? e.message : 'PAT authentication failed');
    } finally {
      setConnecting(false);
    }
  };

  const disconnect = async () => {
    setDisconnecting(true);
    setConnError(null);
    try {
      await disconnectGitHub();
      setConnSuccess('GitHub account disconnected');
      await loadStatus();
    } catch (e) {
      setConnError(e instanceof Error ? e.message : 'Failed to disconnect');
    } finally {
      setDisconnecting(false);
    }
  };

  return {
    status, loading, connecting, disconnecting,
    connError, connSuccess, patToken, setPatToken,
    connectWithOAuth, connectWithPat, disconnect, loadStatus,
  };
}
