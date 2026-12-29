'use client';

import React from 'react';
import { Github, Loader2, CheckCircle2, Unlink, Key } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useTranslations } from '@/lib/i18n';
import type { GitHubStatusResponse } from '@/lib/api/mcp';

interface Props {
  status: GitHubStatusResponse | null;
  loading: boolean;
  connecting: boolean;
  disconnecting: boolean;
  patToken: string;
  hasClientId: boolean;
  onPatChange: (v: string) => void;
  onConnectOAuth: () => void;
  onConnectPat: () => void;
  onDisconnect: () => void;
}

export function GitHubConnectionCard({
  status, loading, connecting, disconnecting, patToken, hasClientId,
  onPatChange, onConnectOAuth, onConnectPat, onDisconnect,
}: Props) {
  const { t } = useTranslations();
  const isConnected = Boolean(status?.authenticated);

  return (
    <div className="rounded-2xl border border-border bg-card p-6 shadow-sm space-y-4">
      <div className="flex items-center justify-between border-b border-border/50 pb-3">
        <div>
          <h3 className="text-sm font-semibold text-foreground">{t('settings.github.connectionTitle')}</h3>
          <p className="text-xs text-muted-foreground">{t('settings.github.connectionDesc')}</p>
        </div>
        <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium ${
          isConnected ? 'bg-emerald-500/10 text-emerald-600' : 'bg-muted text-muted-foreground'
        }`}>
          {isConnected && <CheckCircle2 className="w-3.5 h-3.5" />}
          {isConnected ? t('settings.github.connectedAs', { user: status?.user ?? '' }) : t('settings.github.disconnected')}
        </span>
      </div>
      {isConnected ? (
        <div className="flex justify-end pt-2">
          <Button variant="outline" size="sm" onClick={onDisconnect} disabled={disconnecting} className="text-destructive">
            {disconnecting ? <Loader2 className="w-4 h-4 mr-1.5 animate-spin" /> : <Unlink className="w-4 h-4 mr-1.5" />}
            {t('settings.github.disconnect')}
          </Button>
        </div>
      ) : (
        <div className="space-y-4 pt-1">
          <Button onClick={onConnectOAuth} disabled={connecting || loading || !hasClientId} className="w-full sm:w-auto">
            {connecting ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Github className="w-4 h-4 mr-2" />}
            {t('settings.github.connectOAuth')}
          </Button>
          <div className="flex flex-col sm:flex-row gap-2 pt-2 border-t border-border/40">
            <Input
              type="password"
              placeholder={t('settings.github.patPlaceholder')}
              value={patToken}
              onChange={(e) => onPatChange(e.target.value)}
              className="text-xs"
            />
            <Button variant="secondary" onClick={onConnectPat} disabled={connecting || !patToken.trim()} className="shrink-0">
              <Key className="w-3.5 h-3.5 mr-1.5" />
              {t('settings.github.connectPat')}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
