'use client';

import { useState, useCallback, useEffect } from 'react';
import { fetchGitHubConfig, updateGitHubConfig } from '@/lib/api/mcp';

export function useGitHubAppConfig() {
  const [clientId, setClientId] = useState('');
  const [clientSecret, setClientSecret] = useState('');
  const [hasClientSecret, setHasClientSecret] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);
  const [configError, setConfigError] = useState<string | null>(null);
  const [configSuccess, setConfigSuccess] = useState<string | null>(null);

  const callbackUrl =
    typeof window !== 'undefined' ? `${window.location.origin}/settings?section=github` : '';

  const loadConfig = useCallback(async () => {
    try {
      const cfg = await fetchGitHubConfig();
      setClientId(cfg.client_id || '');
      setHasClientSecret(Boolean(cfg.has_client_secret));
    } catch (e) {
      setConfigError(e instanceof Error ? e.message : 'Failed to load GitHub app config');
    }
  }, []);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  const saveOAuthConfig = async () => {
    setSavingConfig(true);
    setConfigError(null);
    try {
      const updated = await updateGitHubConfig({
        client_id: clientId.trim(),
        client_secret: clientSecret.trim() || undefined,
      });
      setHasClientSecret(updated.has_client_secret);
      setClientSecret('');
      setConfigSuccess('OAuth configuration saved');
      setTimeout(() => setConfigSuccess(null), 3000);
    } catch (e) {
      setConfigError(e instanceof Error ? e.message : 'Failed to save OAuth configuration');
    } finally {
      setSavingConfig(false);
    }
  };

  const copyCallbackUrl = async () => {
    if (!callbackUrl) return;
    await navigator.clipboard.writeText(callbackUrl);
    setConfigSuccess('Callback URL copied to clipboard');
    setTimeout(() => setConfigSuccess(null), 2000);
  };

  return {
    clientId, setClientId, clientSecret, setClientSecret,
    hasClientSecret, savingConfig, configError, configSuccess,
    callbackUrl, saveOAuthConfig, copyCallbackUrl, loadConfig,
  };
}
