'use client';

import React from 'react';
import { Github, Loader2 } from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { useGitHubSettings } from './use-github-settings';
import { GitHubConnectionCard } from './cards/github-connection-card';

export function GitHubSettings() {
  const { t } = useTranslations();
  const gh = useGitHubSettings();

  return (
    <section className="space-y-6">
      <div className="flex items-center gap-3 border-b border-border pb-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10">
          <Github className="h-4 w-4 text-primary" />
        </span>
        <div>
          <h2 className="text-sm font-bold uppercase tracking-wide text-foreground">{t('settings.github.title')}</h2>
          <p className="text-xs text-muted-foreground">{t('settings.github.description')}</p>
        </div>
      </div>
      {gh.error && (
        <div className="p-3 text-xs rounded-xl bg-destructive/10 text-destructive border border-destructive/20">{gh.error}</div>
      )}
      {gh.success && (
        <div className="p-3 text-xs rounded-xl bg-emerald-500/10 text-emerald-600 border border-emerald-500/20">{gh.success}</div>
      )}
      {gh.loading ? (
        <div className="flex justify-center p-8 border border-dashed rounded-2xl border-border">
          <Loader2 className="w-6 h-6 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <div className="space-y-6">
          <GitHubConnectionCard
            status={gh.status}
            loading={gh.loading}
            connecting={gh.connecting}
            disconnecting={gh.disconnecting}
            patToken={gh.patToken}
            hasClientId={Boolean(gh.clientId)}
            onPatChange={gh.setPatToken}
            onConnectOAuth={gh.connectWithOAuth}
            onConnectPat={gh.connectWithPat}
            onDisconnect={gh.disconnect}
          />
        </div>
      )}
    </section>
  );
}
