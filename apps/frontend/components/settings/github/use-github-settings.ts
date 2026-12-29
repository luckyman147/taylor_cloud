'use client';

import { useGitHubConnection } from './hooks/use-github-connection';
import { useGitHubAppConfig } from './hooks/use-github-app-config';
import type { GitHubSettingsHook } from './types';

export function useGitHubSettings(): GitHubSettingsHook {
  const conn = useGitHubConnection();
  const cfg = useGitHubAppConfig();

  return {
    status: conn.status,
    loading: conn.loading,
    connecting: conn.connecting,
    disconnecting: conn.disconnecting,
    savingConfig: cfg.savingConfig,
    error: conn.connError || cfg.configError,
    success: conn.connSuccess || cfg.configSuccess,
    patToken: conn.patToken,
    clientId: cfg.clientId,
    clientSecret: cfg.clientSecret,
    hasClientSecret: cfg.hasClientSecret,
    callbackUrl: cfg.callbackUrl,
    setPatToken: conn.setPatToken,
    setClientId: cfg.setClientId,
    setClientSecret: cfg.setClientSecret,
    connectWithOAuth: conn.connectWithOAuth,
    connectWithPat: conn.connectWithPat,
    disconnect: conn.disconnect,
    saveOAuthConfig: cfg.saveOAuthConfig,
    copyCallbackUrl: cfg.copyCallbackUrl,
  };
}
