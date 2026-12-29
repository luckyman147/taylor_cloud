'use client';

import React, { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Loader2, AlertCircle, CheckCircle2, XCircle, PlugZap, Sparkles } from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { useStatusCache } from '@/lib/context/status-cache';
import {
  PROVIDERS,
  PROVIDER_INFO,
  fetchLlmConfig,
  fetchApiKeyStatus,
  updateApiKeys,
  updateLlmConfig,
  testLlmConnection,
  llmProviderToKeyProvider,
  type LLMProvider,
  type LLMConfigUpdate,
  type LLMHealthCheck,
  type ApiKeyProviderStatus,
} from '@/lib/api/config';
import { StepActions } from '@/components/onboarding/step-shell';

interface LlmStepProps {
  /** May be async (onboarding retries a deferred CV parse) — the saving
   *  spinner stays up until it settles. */
  onContinue: () => void | Promise<void>;
  onBack?: () => void;
  /** An upload is stored and waiting for this provider before it can parse. */
  pendingParse?: boolean;
}

type Status = 'idle' | 'saving' | 'testing';

export function LlmStep({ onContinue, onBack, pendingParse }: LlmStepProps) {
  const { t } = useTranslations();
  const { refreshStatus } = useStatusCache();

  const [provider, setProvider] = useState<LLMProvider>('openai');
  const [model, setModel] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [apiBase, setApiBase] = useState('');
  const [apiKeyStatuses, setApiKeyStatuses] = useState<ApiKeyProviderStatus[]>([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState<Status>('idle');
  const [error, setError] = useState<string | null>(null);
  const [healthCheck, setHealthCheck] = useState<LLMHealthCheck | null>(null);

  const providerInfo = PROVIDER_INFO[provider] ?? PROVIDER_INFO.openai;
  const requiresApiKey = providerInfo.requiresKey ?? true;
  const requiresApiBase = providerInfo.requiresBaseUrl ?? false;
  const baseUrlLabel = providerInfo.baseUrlLabel ?? t('settings.llmConfiguration.baseUrlLabel');
  const baseUrlPlaceholder =
    providerInfo.baseUrlPlaceholder ?? t('settings.llmConfiguration.baseUrlPlaceholder');
  const baseUrlDescription =
    providerInfo.baseUrlDescription ?? t('settings.llmConfiguration.baseUrlDescription');
  const hasStoredApiKey = apiKeyStatuses.some(
    (s) => s.provider === llmProviderToKeyProvider(provider) && s.configured
  );

  useEffect(() => {
    let cancelled = false;
    Promise.all([fetchLlmConfig().catch(() => null), fetchApiKeyStatus().catch(() => null)])
      .then(([config, keyStatus]) => {
        if (cancelled) return;
        if (config) {
          setProvider(config.provider);
          setModel(config.model ?? '');
          setApiBase(config.api_base ?? '');
        }
        setApiKeyStatuses(keyStatus?.providers ?? []);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleProviderChange = (next: LLMProvider) => {
    setProvider(next);
    setModel(PROVIDER_INFO[next].defaultModel);
    setHealthCheck(null);
    if (next === 'ollama' && !apiBase.trim()) setApiBase('http://localhost:11434');
    else if (next === 'openai_compatible' && !apiBase.trim())
      setApiBase('http://localhost:8080/v1');
    else if (next === 'azure_foundry') setApiBase('');
    setApiKey('');
  };

  const buildConfig = (includeTypedKey: boolean): LLMConfigUpdate => {
    const config: LLMConfigUpdate = {
      provider,
      model: model.trim() || providerInfo.defaultModel,
      api_base: apiBase.trim() || null,
      reasoning_effort: '',
    };
    if (includeTypedKey && apiKey.trim()) config.api_key = apiKey.trim();
    return config;
  };

  const handleTest = async () => {
    setStatus('testing');
    setError(null);
    setHealthCheck(null);
    try {
      if (requiresApiBase && !apiBase.trim()) {
        setHealthCheck({
          healthy: false,
          provider,
          model,
          error: t('onboarding.llm.baseUrlRequired', { provider: providerInfo.name }),
        });
        return;
      }
      const result = await testLlmConnection(buildConfig(true));
      setHealthCheck(result);
    } catch (e) {
      setHealthCheck({ healthy: false, provider, model, error: (e as Error).message });
    } finally {
      setStatus('idle');
    }
  };

  const handleSave = async () => {
    setStatus('saving');
    setError(null);
    try {
      if (requiresApiKey && !apiKey.trim() && !hasStoredApiKey) {
        setError(t('onboarding.llm.keyRequired'));
        return;
      }
      if (requiresApiBase && !apiBase.trim()) {
        setError(t('onboarding.llm.baseUrlRequired', { provider: providerInfo.name }));
        return;
      }
      const trimmedKey = apiKey.trim();
      if (trimmedKey) {
        const keyProvider = llmProviderToKeyProvider(provider);
        await updateApiKeys({ [keyProvider]: trimmedKey });
      }
      // Non-secret config only — the key lives in the per-provider store.
      await updateLlmConfig(buildConfig(false));
      await refreshStatus();
      await onContinue();
    } catch (e) {
      setError(e instanceof Error ? e.message : t('onboarding.llm.saveFailed'));
    } finally {
      setStatus('idle');
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center rounded-2xl border border-dashed border-[#e6e3dc] p-8">
        <Loader2 className="h-6 w-6 animate-spin text-steel-grey" />
      </div>
    );
  }

  return (
    <div className="grid gap-5">
      {pendingParse && (
        <p className="flex items-start gap-2 rounded-xl border border-[#e6e3dc] bg-paper-tint px-3 py-2 text-xs text-steel-grey">
          <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />
          {t('onboarding.llm.parsePendingNotice')}
        </p>
      )}
      {/* Provider picker */}
      <div className="space-y-2">
        <Label className="text-xs font-bold uppercase tracking-wider text-ink-soft">
          {t('settings.providerLabel')}
        </Label>
        <div className="flex flex-wrap gap-2">
          {PROVIDERS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => handleProviderChange(p)}
              className={`rounded-full border px-4 py-2 text-xs font-bold uppercase transition-all ${
                provider === p
                  ? 'border-primary bg-primary text-white shadow-sw-xs'
                  : 'border-[#e6e3dc] bg-white text-ink hover:border-primary hover:text-primary'
              }`}
            >
              {PROVIDER_INFO[p].name.split(' ')[0]}
            </button>
          ))}
        </div>
        <p className="text-xs text-steel-grey">
          {t('settings.llmConfiguration.selectedProvider', { provider: providerInfo.name })}
        </p>
      </div>

      <div className="grid gap-5 md:grid-cols-2">
        {/* Model */}
        <div className="space-y-2">
          <Label
            htmlFor="onboarding-model"
            className="text-xs font-bold uppercase tracking-wider text-ink-soft"
          >
            {t('settings.llmConfiguration.modelLabel')}
          </Label>
          <Input
            id="onboarding-model"
            value={model}
            onChange={(e) => setModel(e.target.value)}
            placeholder={providerInfo.defaultModel}
            className="rounded-2xl border-[#e6e3dc] focus:border-primary focus:ring-primary/20"
          />
          <p className="text-xs text-steel-grey">
            {t('settings.llmConfiguration.defaultModel', { model: providerInfo.defaultModel })}
          </p>
        </div>

        {/* API key */}
        <div className="space-y-2">
          <Label
            htmlFor="onboarding-api-key"
            className="text-xs font-bold uppercase tracking-wider text-ink-soft"
          >
            {t('settings.llmConfiguration.apiKeyLabel')}{' '}
            {!requiresApiKey && (
              <span className="text-steel-grey">
                {t('settings.llmConfiguration.apiKeyOptional')}
              </span>
            )}
          </Label>
          <Input
            id="onboarding-api-key"
            type="password"
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder={
              requiresApiKey
                ? t('settings.llmConfiguration.apiKeyPlaceholder')
                : t('settings.llmConfiguration.apiKeyOptionalPlaceholder')
            }
            className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
          />
          {hasStoredApiKey && !apiKey && (
            <p className="text-xs text-steel-grey">
              {t('settings.llmConfiguration.leaveBlankToKeepExistingKey')}
            </p>
          )}
        </div>

        {/* Base URL — shown for Azure (required) and local servers (optional) */}
        {(requiresApiBase || provider === 'ollama' || provider === 'openai_compatible') && (
          <div className="space-y-2">
            <Label
              htmlFor="onboarding-api-base"
              className="text-xs font-bold uppercase tracking-wider text-ink-soft"
            >
              {baseUrlLabel} {requiresApiBase && <span className="text-destructive">*</span>}
            </Label>
            <Input
              id="onboarding-api-base"
              value={apiBase}
              onChange={(e) => setApiBase(e.target.value)}
              placeholder={baseUrlPlaceholder}
              className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
            />
            <p className="text-xs text-steel-grey">{baseUrlDescription}</p>
          </div>
        )}
      </div>

      {error && (
        <p
          className="flex items-center gap-2 rounded-xl border border-red-200 bg-[#fdf3f2] px-3 py-2 text-xs text-red-700"
          role="alert"
        >
          <AlertCircle className="h-4 w-4 shrink-0" />
          {error}
        </p>
      )}

      {healthCheck &&
        (healthCheck.healthy ? (
          <p className="flex items-center gap-2 rounded-xl border border-green-200 bg-green-50 px-3 py-2 text-xs font-bold uppercase tracking-wider text-green-700">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            {t('onboarding.llm.testOk')}
          </p>
        ) : (
          <p className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            <XCircle className="h-4 w-4 shrink-0" />
            {t('onboarding.llm.testFailed')}
            {healthCheck.error ? `: ${healthCheck.error}` : ''}
          </p>
        ))}

      <StepActions>
        <Button
          type="button"
          variant="outline"
          onClick={handleTest}
          disabled={status !== 'idle'}
          className="rounded-full"
        >
          {status === 'testing' ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <PlugZap className="h-4 w-4" />
          )}
          {t('onboarding.llm.test')}
        </Button>
        <Button onClick={handleSave} disabled={status !== 'idle'} className="rounded-full">
          {status === 'saving' ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          {t('onboarding.llm.saveContinue')}
        </Button>
        {onBack && (
          <Button
            type="button"
            variant="ghost"
            onClick={onBack}
            disabled={status !== 'idle'}
            className="rounded-full"
          >
            {t('common.back')}
          </Button>
        )}
      </StepActions>
    </div>
  );
}
