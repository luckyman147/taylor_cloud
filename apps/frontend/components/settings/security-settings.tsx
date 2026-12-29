'use client';

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { QRCodeSVG } from 'qrcode.react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useTranslations } from '@/lib/i18n';
import { apiFetch } from '@/lib/api/client';
import { resetSessionCache, useSession } from '@/lib/auth/session';
import {
  ShieldCheck,
  KeyRound,
  MonitorSmartphone,
  RefreshCw,
  Copy,
  CheckCircle2,
  Loader2,
} from 'lucide-react';
import { PasswordChangeCard } from './security/password-change-card';

type SessionRow = {
  session_id: string;
  issued_at: string;
  expires_at: string;
  ip: string | null;
  user_agent: string | null;
  two_fa_passed: boolean;
  current: boolean;
};

async function readDetail(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    return typeof body?.detail === 'string' ? body.detail : '';
  } catch {
    return '';
  }
}

/** Map the backend's uniform 401 details onto localized copy. */
function useDetailMapper() {
  const { t } = useTranslations();
  return useCallback(
    (detail: string): string => {
      if (detail === 'Invalid credentials') return t('auth.errors.invalidCredentials');
      if (detail === 'Invalid authentication code') return t('auth.twoFa.invalidCode');
      if (detail.startsWith('Too many')) return t('auth.errors.rateLimited');
      return detail || t('auth.errors.generic');
    },
    [t]
  );
}

function RecoveryCodesPanel({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const { t } = useTranslations();
  const [copied, setCopied] = useState(false);

  const copyAll = async () => {
    try {
      await navigator.clipboard.writeText(codes.join('\n'));
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard unavailable — codes are still selectable in the list.
    }
  };

  return (
    <div className="space-y-3 rounded-2xl border border-amber-200 bg-[#fbf6e9] p-4">
      <p className="text-xs font-bold uppercase tracking-wider text-amber-800">
        {t('settings.security.twoFa.recoveryCodes')}
      </p>
      <p className="text-xs text-amber-700">{t('settings.security.twoFa.codesWarning')}</p>
      <ul className="grid grid-cols-2 gap-1.5 font-mono text-sm text-ink">
        {codes.map((code) => (
          <li key={code} className="rounded-md border border-amber-200 bg-white px-2 py-1">
            {code}
          </li>
        ))}
      </ul>
      <div className="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          onClick={copyAll}
          className="gap-1 rounded-full text-xs"
        >
          {copied ? <CheckCircle2 className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
          {copied ? t('settings.security.twoFa.copied') : t('settings.security.twoFa.copy')}
        </Button>
        <Button size="sm" onClick={onDone} className="rounded-full text-xs">
          {t('settings.security.twoFa.done')}
        </Button>
      </div>
    </div>
  );
}

function SectionHeader({ icon: Icon, title }: { icon: typeof ShieldCheck; title: string }) {
  return (
    <div className="flex items-center gap-3 border-b border-[#e6e3dc] pb-3">
      <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10">
        <Icon className="h-4 w-4 text-primary" />
      </span>
      <h2 className="text-sm font-bold uppercase tracking-wide text-ink">{title}</h2>
    </div>
  );
}

function InlineMessage({
  kind,
  children,
}: {
  kind: 'error' | 'success';
  children: React.ReactNode;
}) {
  return (
    <p
      role={kind === 'error' ? 'alert' : 'status'}
      className={
        kind === 'error'
          ? 'rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700'
          : 'rounded-lg border border-green-200 bg-green-50 px-3 py-2 text-sm text-green-700'
      }
    >
      {children}
    </p>
  );
}

export function SecuritySettings() {
  const { t } = useTranslations();
  const router = useRouter();
  const session = useSession();
  const mapDetail = useDetailMapper();
  const totpEnabled = Boolean(session?.user?.totp_enabled);

  // --- 2FA ---
  const [enroll, setEnroll] = useState<{ secret: string; uri: string } | null>(null);
  const [activateCode, setActivateCode] = useState('');
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [remaining, setRemaining] = useState<number | null>(null);
  const [twoFaBusy, setTwoFaBusy] = useState(false);
  const [twoFaMsg, setTwoFaMsg] = useState<{ kind: 'error' | 'success'; text: string } | null>(
    null
  );
  // Regenerate / disable forms (password + current code).
  const [regenOpen, setRegenOpen] = useState(false);
  const [regenPassword, setRegenPassword] = useState('');
  const [regenCode, setRegenCode] = useState('');
  const [disableOpen, setDisableOpen] = useState(false);
  const [disablePassword, setDisablePassword] = useState('');
  const [disableCode, setDisableCode] = useState('');

  // --- Sessions ---
  const [sessions, setSessions] = useState<SessionRow[] | null>(null);
  const [sessionsError, setSessionsError] = useState<string | null>(null);
  const [revoking, setRevoking] = useState<string | null>(null);

  const loadSessions = useCallback(async () => {
    try {
      const res = await apiFetch('/auth/sessions');
      if (res.ok) {
        const body = (await res.json()) as { sessions: SessionRow[] };
        setSessions(body.sessions);
        setSessionsError(null);
      } else {
        setSessions([]);
        setSessionsError(mapDetail(await readDetail(res)));
      }
    } catch {
      setSessions([]);
      setSessionsError(t('auth.errors.network'));
    }
  }, [mapDetail, t]);

  const loadRecoveryRemaining = useCallback(async () => {
    if (!totpEnabled) return;
    try {
      const res = await apiFetch('/auth/2fa/recovery-codes');
      if (res.ok) {
        const body = (await res.json()) as { remaining: number };
        setRemaining(body.remaining);
      }
    } catch {
      // Non-critical — count stays hidden.
    }
  }, [totpEnabled]);

  useEffect(() => {
    void loadSessions();
    void loadRecoveryRemaining();
  }, [loadSessions, loadRecoveryRemaining]);

  const onEnroll = async (force = false) => {
    setTwoFaMsg(null);
    setTwoFaBusy(true);
    try {
      const res = await apiFetch('/auth/2fa/enroll', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ force }),
      });
      if (res.ok) {
        const body = (await res.json()) as { secret: string; uri: string };
        setEnroll(body);
      } else {
        setTwoFaMsg({ kind: 'error', text: mapDetail(await readDetail(res)) });
      }
    } catch {
      setTwoFaMsg({ kind: 'error', text: t('auth.errors.network') });
    } finally {
      setTwoFaBusy(false);
    }
  };

  const onActivate = async (event: React.FormEvent) => {
    event.preventDefault();
    setTwoFaMsg(null);
    setTwoFaBusy(true);
    try {
      const res = await apiFetch('/auth/2fa/activate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: activateCode }),
      });
      if (res.ok) {
        const body = (await res.json()) as { codes: string[] };
        setEnroll(null);
        setActivateCode('');
        setRecoveryCodes(body.codes);
        setRemaining(body.codes.length);
        resetSessionCache();
      } else {
        setTwoFaMsg({ kind: 'error', text: mapDetail(await readDetail(res)) });
      }
    } catch {
      setTwoFaMsg({ kind: 'error', text: t('auth.errors.network') });
    } finally {
      setTwoFaBusy(false);
    }
  };

  const onRegenerate = async (event: React.FormEvent) => {
    event.preventDefault();
    setTwoFaMsg(null);
    setTwoFaBusy(true);
    try {
      const res = await apiFetch('/auth/2fa/recovery-codes/regenerate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: regenPassword, code: regenCode }),
      });
      if (res.ok) {
        const body = (await res.json()) as { codes: string[] };
        setRecoveryCodes(body.codes);
        setRemaining(body.codes.length);
        setRegenOpen(false);
        setRegenPassword('');
        setRegenCode('');
      } else {
        setTwoFaMsg({ kind: 'error', text: mapDetail(await readDetail(res)) });
      }
    } catch {
      setTwoFaMsg({ kind: 'error', text: t('auth.errors.network') });
    } finally {
      setTwoFaBusy(false);
    }
  };

  const onDisable = async (event: React.FormEvent) => {
    event.preventDefault();
    setTwoFaMsg(null);
    setTwoFaBusy(true);
    try {
      const res = await apiFetch('/auth/2fa/disable', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: disablePassword, code: disableCode }),
      });
      if (res.ok) {
        setDisableOpen(false);
        setDisablePassword('');
        setDisableCode('');
        setRemaining(null);
        resetSessionCache();
        setTwoFaMsg({ kind: 'success', text: t('settings.security.twoFa.disabled') });
      } else {
        setTwoFaMsg({ kind: 'error', text: mapDetail(await readDetail(res)) });
      }
    } catch {
      setTwoFaMsg({ kind: 'error', text: t('auth.errors.network') });
    } finally {
      setTwoFaBusy(false);
    }
  };

  const onRevoke = async (row: SessionRow) => {
    setRevoking(row.session_id);
    try {
      const res = await apiFetch(`/auth/sessions/${row.session_id}`, { method: 'DELETE' });
      if (res.ok) {
        const body = (await res.json()) as { was_current: boolean };
        if (body.was_current) {
          resetSessionCache();
          window.location.assign('/login');
          return;
        }
        setSessions((prev) => prev?.filter((s) => s.session_id !== row.session_id) ?? prev);
      } else {
        setSessionsError(mapDetail(await readDetail(res)));
      }
    } catch {
      setSessionsError(t('auth.errors.network'));
    } finally {
      setRevoking(null);
    }
  };

  const busyIcon = <Loader2 className="h-3.5 w-3.5 animate-spin" />;

  return (
    <div className="space-y-10">
      {/* Password */}
      <PasswordChangeCard
        hasPassword={session?.user?.has_password ?? true}
        totpEnabled={totpEnabled}
        onSuccess={() => void loadSessions()}
      />

      {/* Two-factor authentication */}
      <section className="space-y-4">
        <SectionHeader icon={ShieldCheck} title={t('settings.security.twoFa.title')} />

        {recoveryCodes && (
          <RecoveryCodesPanel codes={recoveryCodes} onDone={() => setRecoveryCodes(null)} />
        )}

        {twoFaMsg && <InlineMessage kind={twoFaMsg.kind}>{twoFaMsg.text}</InlineMessage>}

        {!totpEnabled && !enroll && (
          <div className="flex max-w-xl flex-col gap-3 rounded-2xl border border-[#e6e3dc] bg-secondary/40 p-4">
            <p className="text-sm text-ink-soft">{t('settings.security.twoFa.disabledDesc')}</p>
            <div>
              <Button onClick={() => onEnroll()} disabled={twoFaBusy} className="rounded-full">
                {twoFaBusy && busyIcon}
                {t('settings.security.twoFa.enable')}
              </Button>
            </div>
          </div>
        )}

        {!totpEnabled && enroll && (
          <div className="space-y-4 rounded-2xl border border-[#e6e3dc] bg-white p-4">
            <p className="text-sm text-ink-soft">{t('settings.security.twoFa.scan')}</p>
            <div className="flex flex-wrap items-start gap-6">
              <div className="rounded-xl border border-[#e6e3dc] bg-white p-3">
                <QRCodeSVG value={enroll.uri} size={176} />
              </div>
              <div className="min-w-0 space-y-3">
                <div className="space-y-1">
                  <p className="text-xs font-bold uppercase tracking-wider text-ink-soft">
                    {t('settings.security.twoFa.manualKey')}
                  </p>
                  <p className="break-all font-mono text-sm text-ink">{enroll.secret}</p>
                </div>
                <form onSubmit={onActivate} className="space-y-3">
                  <div className="space-y-2">
                    <Label
                      htmlFor="activate-code"
                      className="text-xs font-bold uppercase tracking-wider text-ink-soft"
                    >
                      {t('settings.security.twoFa.verifyCode')}
                    </Label>
                    <Input
                      id="activate-code"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      value={activateCode}
                      onChange={(e) => setActivateCode(e.target.value.trim())}
                      placeholder={t('auth.twoFa.codePlaceholder')}
                      className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
                      required
                    />
                    <p className="text-xs leading-relaxed text-ink-soft">
                      {t('settings.security.twoFa.clockHint')}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <Button type="submit" disabled={twoFaBusy} className="rounded-full">
                      {twoFaBusy && busyIcon}
                      {t('settings.security.twoFa.activate')}
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      className="rounded-full"
                      disabled={twoFaBusy}
                      onClick={() => onEnroll(true)}
                    >
                      {t('settings.security.twoFa.startOver')}
                    </Button>
                    <Button
                      type="button"
                      variant="outline"
                      className="rounded-full"
                      onClick={() => {
                        setEnroll(null);
                        setActivateCode('');
                        setTwoFaMsg(null);
                      }}
                    >
                      {t('common.cancel')}
                    </Button>
                  </div>
                </form>
              </div>
            </div>
          </div>
        )}

        {totpEnabled && (
          <div className="space-y-4">
            <div className="flex max-w-xl flex-col gap-3 rounded-2xl border border-[#e6e3dc] bg-secondary/40 p-4">
              <div className="flex items-center gap-2 text-sm font-bold text-ink">
                <CheckCircle2 className="h-4 w-4 text-green-600" />
                {t('settings.security.twoFa.enabledDesc')}
              </div>
              {remaining !== null && (
                <p className="text-xs text-steel-grey">
                  {t('settings.security.twoFa.recoveryRemaining', { count: remaining })}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1 rounded-full text-xs"
                  onClick={() => {
                    setRegenOpen((v) => !v);
                    setDisableOpen(false);
                    setTwoFaMsg(null);
                  }}
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  {t('settings.security.twoFa.newRecovery')}
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1 rounded-full text-xs text-red-600"
                  onClick={() => {
                    setDisableOpen((v) => !v);
                    setRegenOpen(false);
                    setTwoFaMsg(null);
                  }}
                >
                  {t('settings.security.twoFa.disable')}
                </Button>
              </div>
            </div>

            {regenOpen && (
              <form
                onSubmit={onRegenerate}
                className="grid max-w-xl gap-3 rounded-2xl border border-[#e6e3dc] bg-white p-4"
              >
                <div className="space-y-2">
                  <Label
                    htmlFor="regen-password"
                    className="text-xs font-bold uppercase tracking-wider text-ink-soft"
                  >
                    {t('settings.security.password.current')}
                  </Label>
                  <Input
                    id="regen-password"
                    type="password"
                    autoComplete="current-password"
                    value={regenPassword}
                    onChange={(e) => setRegenPassword(e.target.value)}
                    className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
                    required
                  />
                </div>
                <div className="space-y-2">
                  <Label
                    htmlFor="regen-code"
                    className="text-xs font-bold uppercase tracking-wider text-ink-soft"
                  >
                    {t('settings.security.twoFa.verifyCode')}
                  </Label>
                  <Input
                    id="regen-code"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    value={regenCode}
                    onChange={(e) => setRegenCode(e.target.value.trim())}
                    placeholder={t('auth.twoFa.codePlaceholder')}
                    className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
                    required
                  />
                </div>
                <div>
                  <Button type="submit" disabled={twoFaBusy} className="rounded-full">
                    {twoFaBusy && busyIcon}
                    {t('settings.security.twoFa.generate')}
                  </Button>
                </div>
              </form>
            )}

            {disableOpen && (
              <form
                onSubmit={onDisable}
                className="grid max-w-xl gap-3 rounded-2xl border border-red-200 bg-[#fdf3f2] p-4"
              >
                <div className="space-y-2">
                  <Label
                    htmlFor="disable-password"
                    className="text-xs font-bold uppercase tracking-wider text-ink-soft"
                  >
                    {t('settings.security.password.current')}
                  </Label>
                  <Input
                    id="disable-password"
                    type="password"
                    autoComplete="current-password"
                    value={disablePassword}
                    onChange={(e) => setDisablePassword(e.target.value)}
                    className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
                    required
                  />
                </div>
                <div className="space-y-2">
                  <Label
                    htmlFor="disable-code"
                    className="text-xs font-bold uppercase tracking-wider text-ink-soft"
                  >
                    {t('settings.security.twoFa.verifyCode')}
                  </Label>
                  <Input
                    id="disable-code"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    value={disableCode}
                    onChange={(e) => setDisableCode(e.target.value.trim())}
                    placeholder={t('auth.twoFa.codePlaceholder')}
                    className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
                    required
                  />
                </div>
                <div>
                  <Button
                    type="submit"
                    variant="destructive"
                    disabled={twoFaBusy}
                    className="rounded-full"
                  >
                    {twoFaBusy && busyIcon}
                    {t('settings.security.twoFa.confirmDisable')}
                  </Button>
                </div>
              </form>
            )}
          </div>
        )}
      </section>

      {/* Sessions */}
      <section className="space-y-4">
        <SectionHeader icon={MonitorSmartphone} title={t('settings.security.sessions.title')} />
        {sessionsError && <InlineMessage kind="error">{sessionsError}</InlineMessage>}
        {sessions === null ? (
          <div className="flex justify-center rounded-2xl border border-dashed border-[#e6e3dc] p-6">
            <Loader2 className="h-5 w-5 animate-spin text-steel-grey" />
          </div>
        ) : sessions.length === 0 ? (
          <p className="text-sm text-steel-grey">{t('settings.security.sessions.empty')}</p>
        ) : (
          <ul className="grid max-w-2xl gap-2">
            {sessions.map((row) => (
              <li
                key={row.session_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#e6e3dc] bg-white p-3 shadow-sw-xs"
              >
                <div className="min-w-0 space-y-0.5">
                  <p className="truncate text-sm font-medium text-ink">
                    {row.user_agent || t('settings.security.sessions.unknownDevice')}
                    {row.current && (
                      <span className="ml-2 rounded-full border border-[#e6e3dc] bg-secondary px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-ink-soft">
                        {t('settings.security.sessions.current')}
                      </span>
                    )}
                  </p>
                  <p className="text-xs text-steel-grey">
                    {row.ip ? `${row.ip} · ` : ''}
                    {t('settings.security.sessions.issuedAt', {
                      date: new Date(row.issued_at).toLocaleString(),
                    })}
                  </p>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1 rounded-full text-xs"
                  disabled={revoking === row.session_id}
                  onClick={() => onRevoke(row)}
                >
                  {revoking === row.session_id ? busyIcon : null}
                  {row.current
                    ? t('settings.security.sessions.signOut')
                    : t('settings.security.sessions.revoke')}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
