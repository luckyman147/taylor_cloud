'use client';

import React, { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Loader2, AlertCircle, CheckCircle2, Mail, Github } from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { fetchEmailConfig, updateEmailConfig } from '@/lib/api/email';
import { GitHubImportButton } from '@/components/profile/github-import-button';
import { StepActions } from '@/components/onboarding/step-shell';

interface IntegrationsStepProps {
  onContinue: () => void;
  onBack?: () => void;
  gmailDone: boolean;
  githubDone: boolean;
  onGmailSaved: () => void;
  onGithubImported: () => void;
}

export function IntegrationsStep({
  onContinue,
  onBack,
  gmailDone,
  githubDone,
  onGmailSaved,
  onGithubImported,
}: IntegrationsStepProps) {
  const { t } = useTranslations();

  const [senderEmail, setSenderEmail] = useState('');
  const [password, setPassword] = useState('');
  const [smtpHost, setSmtpHost] = useState('');
  const [smtpPort, setSmtpPort] = useState(587);
  const [useTls, setUseTls] = useState(true);
  const [hasPassword, setHasPassword] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(gmailDone);
  const [error, setError] = useState<string | null>(null);
  const [githubNotice, setGithubNotice] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchEmailConfig()
      .then((cfg) => {
        if (cancelled) return;
        setSenderEmail(cfg.sender_email ?? '');
        setSmtpHost(cfg.smtp_host ?? '');
        setSmtpPort(cfg.smtp_port ?? 587);
        setUseTls(cfg.use_tls ?? true);
        setHasPassword(Boolean(cfg.has_password));
      })
      .catch(() => {
        // Config load failure just leaves the fields blank for first-time setup.
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleSaveGmail = async () => {
    setError(null);
    if (!senderEmail.trim()) {
      setError(t('onboarding.integrations.gmailEmailRequired'));
      return;
    }
    setSaving(true);
    try {
      await updateEmailConfig({
        smtp_host: smtpHost.trim() || 'smtp.gmail.com',
        smtp_port: Number(smtpPort) || 587,
        use_tls: useTls,
        sender_email: senderEmail.trim(),
        password: password || undefined,
      });
      setHasPassword(password !== '' || hasPassword);
      setPassword('');
      setSaved(true);
      onGmailSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : t('settings.email.saveFailed'));
    } finally {
      setSaving(false);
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
    <div className="grid gap-4">
      <div className="grid gap-4 md:grid-cols-2">
        {/* Gmail (SMTP/IMAP credentials) */}
        <section className="flex flex-col border border-[#e6e3dc] bg-white p-5">
          <div className="mb-4 flex h-12 w-12 items-center justify-center border border-[#e6e3dc] bg-primary text-white">
            <Mail className="h-6 w-6" aria-hidden="true" />
          </div>
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-bold uppercase tracking-wider text-primary">
              {t('onboarding.integrations.gmailTitle')}
            </p>
            {saved && (
              <span className="flex items-center gap-1 text-xs font-bold uppercase text-green-700">
                <CheckCircle2 className="h-3.5 w-3.5" />
                {t('onboarding.integrations.gmailSaved')}
              </span>
            )}
          </div>
          <p className="mt-2 text-sm text-steel-grey">
            {t('onboarding.integrations.gmailDescription')}
          </p>

          <div className="mt-4 grid gap-3">
            <div className="space-y-1">
              <Label
                htmlFor="onboarding-gmail-email"
                className="text-xs uppercase tracking-wider text-ink-soft"
              >
                {t('settings.email.senderEmail')}
              </Label>
              <Input
                id="onboarding-gmail-email"
                type="email"
                value={senderEmail}
                onChange={(e) => setSenderEmail(e.target.value)}
                placeholder="you@gmail.com"
                className="rounded-lg border-ink bg-white focus-visible:border-primary"
              />
            </div>
            <div className="space-y-1">
              <Label
                htmlFor="onboarding-gmail-password"
                className="text-xs uppercase tracking-wider text-ink-soft"
              >
                {t('settings.email.password')}
              </Label>
              <Input
                id="onboarding-gmail-password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={
                  hasPassword
                    ? t('settings.email.passwordSet')
                    : t('settings.email.passwordPlaceholder')
                }
                className="rounded-lg border-ink bg-white focus-visible:border-primary"
              />
              <p className="text-xs text-steel-grey">{t('settings.email.passwordHint')}</p>
            </div>
          </div>

          <Button
            type="button"
            variant="outline"
            onClick={handleSaveGmail}
            disabled={saving}
            className="mt-4 w-full rounded-full"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
            {saved ? t('settings.email.save') : t('onboarding.integrations.gmailSave')}
          </Button>
        </section>

        {/* GitHub */}
        <section className="flex flex-col border border-[#e6e3dc] bg-white p-5 shadow-sm">
          <div className="mb-4 flex h-12 w-12 items-center justify-center border border-[#e6e3dc] bg-ink text-white">
            <Github className="h-6 w-6" aria-hidden="true" />
          </div>
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-bold uppercase tracking-wider text-primary">
              {t('onboarding.integrations.githubTitle')}
            </p>
            {githubDone && (
              <span className="flex items-center gap-1 text-xs font-bold uppercase text-green-700">
                <CheckCircle2 className="h-3.5 w-3.5" />
                {t('onboarding.integrations.githubConnected')}
              </span>
            )}
          </div>
          <p className="mt-2 text-sm text-steel-grey">
            {t('onboarding.integrations.githubDescription')}
          </p>
          <div className="mt-4">
            <GitHubImportButton
              onImported={() => {
                setGithubNotice(t('onboarding.integrations.githubImported'));
                onGithubImported();
              }}
            />
            {githubNotice && (
              <p className="mt-3 flex items-center gap-2 text-xs font-bold uppercase text-green-700">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                {githubNotice}
              </p>
            )}
          </div>
        </section>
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

      <StepActions>
        <Button onClick={onContinue} className="rounded-full">
          {t('onboarding.integrations.finish')}
        </Button>
        {onBack && (
          <Button type="button" variant="ghost" onClick={onBack} className="rounded-full">
            {t('common.back')}
          </Button>
        )}
      </StepActions>
    </div>
  );
}
