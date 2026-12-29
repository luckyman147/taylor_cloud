'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Linkedin, Loader2, CheckCircle2, XCircle } from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  fetchLinkedInSession,
  saveLinkedInSession,
  deleteLinkedInSession,
} from '@/lib/api/linkedin';

type Status = 'idle' | 'loading' | 'saving' | 'saved' | 'error' | 'deleting';

export function LinkedInSettings() {
  const { t } = useTranslations();
  const [status, setStatus] = useState<Status>('loading');
  const [configured, setConfigured] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<string | null>(null);
  const [liAt, setLiAt] = useState('');
  const [jsessionid, setJsessionid] = useState('');
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setStatus('loading');
    try {
      const s = await fetchLinkedInSession();
      setConfigured(s.configured);
      setUpdatedAt(s.updated_at);
      setStatus('idle');
    } catch {
      // Not signed in or backend unreachable — show the form anyway.
      setStatus('idle');
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSave = async () => {
    if (!liAt.trim()) {
      setError(t('settings.linkedin.errors.liAtRequired'));
      setStatus('error');
      return;
    }
    setStatus('saving');
    setError(null);
    try {
      const s = await saveLinkedInSession({
        li_at: liAt.trim(),
        jsessionid: jsessionid.trim(),
      });
      setConfigured(s.configured);
      setUpdatedAt(s.updated_at);
      setLiAt('');
      setJsessionid('');
      setStatus('saved');
      setTimeout(() => setStatus('idle'), 2000);
    } catch (err) {
      setError((err as Error).message || t('settings.linkedin.errors.saveFailed'));
      setStatus('error');
    }
  };

  const handleUnlink = async () => {
    setStatus('deleting');
    setError(null);
    try {
      await deleteLinkedInSession();
      setConfigured(false);
      setUpdatedAt(null);
      setStatus('idle');
    } catch (err) {
      setError((err as Error).message || t('settings.linkedin.errors.unlinkFailed'));
      setStatus('error');
    }
  };

  return (
    <section className="space-y-6">
      <div className="flex items-center gap-3 border-b border-[#e6e3dc] pb-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10">
          <Linkedin className="h-4 w-4 text-primary" />
        </span>
        <div>
          <h2 className="text-sm font-bold uppercase tracking-wide text-ink">
            {t('settings.linkedin.title')}
          </h2>
          <p className="text-xs text-steel-grey">{t('settings.linkedin.description')}</p>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-destructive/20 bg-destructive/10 p-3 text-xs text-destructive">
          {error}
        </div>
      )}
      {status === 'saved' && (
        <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/10 p-3 text-xs text-emerald-600">
          {t('settings.linkedin.saved')}
        </div>
      )}

      {/* Status row */}
      <div className="flex items-center justify-between rounded-2xl border border-[#e6e3dc] bg-secondary/40 p-4">
        <div className="flex items-center gap-2">
          {configured ? (
            <CheckCircle2 className="h-4 w-4 text-success" />
          ) : (
            <XCircle className="h-4 w-4 text-amber-500" />
          )}
          <span className="text-sm font-medium text-ink">
            {configured
              ? t('settings.linkedin.configured')
              : t('settings.linkedin.notConfigured')}
          </span>
          {configured && updatedAt && (
            <span className="text-xs text-steel-grey">
              {t('settings.linkedin.updatedAt', { date: new Date(updatedAt).toLocaleString() })}
            </span>
          )}
        </div>
        {configured && (
          <Button
            variant="outline"
            size="sm"
            onClick={handleUnlink}
            disabled={status === 'deleting'}
            className="rounded-full text-xs"
          >
            {status === 'deleting' ? (
              <Loader2 className="h-3 w-3 animate-spin" />
            ) : (
              t('settings.linkedin.unlink')
            )}
          </Button>
        )}
      </div>

      {/* Cookie paste form */}
      <div className="space-y-4">
        <p className="text-xs text-steel-grey">{t('settings.linkedin.howTo')}</p>
        <div className="space-y-2">
          <Label
            htmlFor="liAt"
            className="text-xs font-bold uppercase tracking-wider text-ink-soft"
          >
            {t('settings.linkedin.liAtLabel')} <span className="text-destructive">*</span>
          </Label>
          <Input
            id="liAt"
            type="password"
            value={liAt}
            onChange={(e) => setLiAt(e.target.value)}
            placeholder={t('settings.linkedin.liAtPlaceholder')}
            className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
            autoComplete="off"
          />
        </div>
        <div className="space-y-2">
          <Label
            htmlFor="jsessionid"
            className="text-xs font-bold uppercase tracking-wider text-ink-soft"
          >
            {t('settings.linkedin.jsessionidLabel')}
          </Label>
          <Input
            id="jsessionid"
            type="password"
            value={jsessionid}
            onChange={(e) => setJsessionid(e.target.value)}
            placeholder={t('settings.linkedin.jsessionidPlaceholder')}
            className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
            autoComplete="off"
          />
        </div>
        <Button
          onClick={handleSave}
          disabled={status === 'saving' || status === 'loading'}
          className="rounded-full"
        >
          {status === 'saving' ? (
            <Loader2 className="mr-1 h-3 w-3 animate-spin" />
          ) : null}
          {t('settings.linkedin.save')}
        </Button>
      </div>
    </section>
  );
}
