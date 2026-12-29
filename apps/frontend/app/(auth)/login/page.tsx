'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Image from 'next/image';
import Link from 'next/link';
import { Eye, EyeOff } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useTranslations } from '@/lib/i18n';
import { apiFetch } from '@/lib/api/client';
import { resetSessionCache, safeNextPath, useSession } from '@/lib/auth/session';
import { getLastLoginMethod, type LoginMethod } from '@/lib/auth/last-login';
import { OAuthLoginButtons } from '@/components/auth/oauth-login-buttons';
import { LastUsedPill } from '@/components/auth/last-used-pill';

/** Backend OAuth failure codes → i18n keys (?error=… on return from providers). */
const OAUTH_ERROR_KEYS: Record<string, string> = {
  google_invalid_state: 'auth.google.invalid_state',
  google_exchange_failed: 'auth.google.exchange_failed',
  google_no_email: 'auth.google.no_email',
  google_link_required: 'auth.google.link_required',
  google_provision_failed: 'auth.google.provision_failed',
  github_invalid_state: 'auth.github.invalid_state',
  github_exchange_failed: 'auth.github.exchange_failed',
  github_no_email: 'auth.github.no_email',
  github_link_required: 'auth.github.link_required',
  github_provision_failed: 'auth.github.provision_failed',
  linkedin_invalid_state: 'auth.linkedin.invalid_state',
  linkedin_exchange_failed: 'auth.linkedin.exchange_failed',
  linkedin_no_email: 'auth.linkedin.no_email',
  linkedin_link_required: 'auth.linkedin.link_required',
  linkedin_provision_failed: 'auth.linkedin.provision_failed',
};

export default function LoginPage() {
  const { t } = useTranslations();
  const router = useRouter();
  const session = useSession();
  const [identifier, setIdentifier] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  // Backend says the account exists but its email is unverified (403
  // requires_verification, only when a platform SMTP is configured).
  const [needsVerification, setNeedsVerification] = useState(false);
  const [resendState, setResendState] = useState<'idle' | 'sending' | 'sent'>('idle');
  // Method that succeeded last visit (readable rm_last_login cookie) — only
  // drives the "Last used" tag, never any auth decision.
  const [lastUsed, setLastUsed] = useState<LoginMethod | null>(null);

  useEffect(() => {
    setLastUsed(getLastLoginMethod());
  }, []);

  const nextPath =
    typeof window === 'undefined' ? '/dashboard' : safeNextPath(window.location.search);

  // Already signed in (or auth disabled) → don't show a login form; an
  // unfinished profile heads to the wizard first (an explicit ?next= wins —
  // the gate re-enforces the wizard on app routes anyway).
  useEffect(() => {
    if (!session) return;
    if (!session.auth_enabled || session.user) {
      const target =
        session.auth_enabled && session.user?.is_completed === false && nextPath === '/dashboard'
          ? '/onboarding'
          : nextPath;
      router.replace(target);
    }
  }, [session, router, nextPath]);

  // Surface OAuth failures carried back as /login?error=…, then clean the URL.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const code = new URLSearchParams(window.location.search).get('error');
    if (code) {
      const key = OAUTH_ERROR_KEYS[code];
      setError(key ? t(key) : t('auth.errors.generic'));
      window.history.replaceState(null, '', window.location.pathname);
    }
  }, [t]);

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await apiFetch('/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ identifier, password }),
      });
      if (res.ok) {
        const body = (await res.json()) as {
          two_fa_required: boolean;
          user?: { is_completed?: boolean } | null;
        };
        resetSessionCache();
        const target =
          session?.auth_enabled && body.user?.is_completed === false && nextPath === '/dashboard'
            ? '/onboarding'
            : nextPath;
        if (body.two_fa_required) {
          router.push(`/2fa?next=${encodeURIComponent(target)}`);
        } else {
          router.push(target);
        }
        return;
      }
      if (res.status === 401) setError(t('auth.login.invalidCredentials'));
      else if (res.status === 429) setError(t('auth.errors.rateLimited'));
      else if (res.status === 403) {
        const body = (await res.json().catch(() => null)) as {
          detail?: { code?: string };
        } | null;
        if (body?.detail?.code === 'requires_verification') {
          setNeedsVerification(true);
          setError(null);
        } else {
          setError(t('auth.errors.generic'));
        }
      } else setError(t('auth.errors.generic'));
    } catch {
      setError(t('auth.errors.network'));
    } finally {
      setSubmitting(false);
    }
  };

  const onResend = async () => {
    if (!identifier.includes('@')) return;
    setError(null);
    setResendState('sending');
    try {
      const res = await apiFetch('/auth/resend-verification', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: identifier.trim() }),
      });
      if (res.ok) {
        setResendState('sent');
        return;
      }
      if (res.status === 429) setError(t('auth.errors.rateLimited'));
      else setError(t('auth.errors.generic'));
    } catch {
      setError(t('auth.errors.network'));
    } finally {
      setResendState((prev) => (prev === 'sent' ? prev : 'idle'));
    }
  };

  const onGoogle = () => {
    setError(null);
    if (!session?.google_enabled) {
      setError(t('auth.login.googleNotConfigured'));
      return;
    }
    window.location.assign('/api/v1/auth/google/start');
  };

  const onGitHub = () => {
    setError(null);
    if (!session?.github_enabled) {
      setError(t('auth.login.githubNotConfigured'));
      return;
    }
    window.location.assign('/api/v1/auth/github/start');
  };

  const onLinkedIn = () => {
    setError(null);
    if (!session?.linkedin_enabled) {
      setError(t('auth.login.linkedinNotConfigured'));
      return;
    }
    window.location.assign('/api/v1/auth/linkedin/start');
  };

  return (
    <div className="flex flex-col gap-7">
      {/* Compact brand — only where the side panel is hidden */}
      <Link href="/" className="flex items-center gap-2.5 lg:hidden">
        <Image
          src="/logo.png"
          alt="Taylor"
          width={28}
          height={28}
          unoptimized
          className="h-7 w-7"
        />
        <span className="text-sm font-bold tracking-wide text-ink">Taylor</span>
      </Link>

      <header className="space-y-2">
        <h1 className="text-4xl font-bold uppercase leading-none tracking-tight text-ink">
          {t('auth.login.title')}
        </h1>
        <p className="text-xs uppercase tracking-wide text-ink-soft">{t('auth.login.subtitle')}</p>
      </header>

      <OAuthLoginButtons
        disabled={!session || submitting}
        lastUsed={lastUsed}
        onGoogle={onGoogle}
        onGitHub={onGitHub}
        onLinkedIn={onLinkedIn}
      />

      <div className="flex items-center gap-3 text-xs uppercase tracking-wider text-ink-soft">
        <span className="h-px flex-1 bg-[#e6e3dc]" />
        {t('auth.login.or')}
        <span className="h-px flex-1 bg-[#e6e3dc]" />
      </div>

      {lastUsed === 'password' && (
        <div className="flex justify-center">
          <LastUsedPill />
        </div>
      )}

      <form onSubmit={onSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label
            htmlFor="identifier"
            className="text-xs font-bold uppercase tracking-wider text-ink-soft"
          >
            {t('auth.login.identifier')}
          </Label>
          <Input
            id="identifier"
            name="identifier"
            autoComplete="username"
            value={identifier}
            onChange={(e) => setIdentifier(e.target.value)}
            placeholder={t('auth.login.identifierPlaceholder')}
            className="rounded-xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
            required
          />
        </div>
        <div className="space-y-2">
          <Label
            htmlFor="password"
            className="text-xs font-bold uppercase tracking-wider text-ink-soft"
          >
            {t('auth.login.password')}
          </Label>
          <div className="relative">
            <Input
              id="password"
              name="password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="rounded-xl border-[#e6e3dc] bg-white pr-11 focus:border-[#e6e3dc] focus:ring-primary/20"
              required
            />
            <button
              type="button"
              onClick={() => setShowPassword((prev) => !prev)}
              aria-label={t('auth.login.togglePasswordVisibility')}
              aria-pressed={showPassword}
              className="absolute inset-y-0 right-0 flex w-11 items-center justify-center text-steel-grey transition-colors hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 rounded-r-xl"
            >
              {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
            </button>
          </div>
        </div>

        {needsVerification && (
          <div className="space-y-2 rounded-xl border border-[#e6e3dc] bg-paper-tint px-4 py-3 text-sm text-ink-soft">
            <p>{t('auth.login.needsVerification')}</p>
            {identifier.includes('@') && resendState !== 'sent' && (
              <button
                type="button"
                onClick={onResend}
                disabled={resendState === 'sending'}
                className="font-medium text-primary underline-offset-4 hover:underline disabled:opacity-60"
              >
                {resendState === 'sending' ? t('common.loading') : t('auth.resend.button')}
              </button>
            )}
            {resendState === 'sent' && <p>{t('auth.resend.sent')}</p>}
          </div>
        )}

        {error && (
          <p
            role="alert"
            className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
          >
            {error}
          </p>
        )}

        <Button
          type="submit"
          className="w-full rounded-xl transition-transform duration-150 active:scale-[0.98]"
          disabled={submitting}
        >
          {submitting ? t('common.loading') : t('auth.login.submit')}
        </Button>
      </form>

      <p className="text-center text-sm text-ink-soft">
        {t('auth.login.noAccount')}{' '}
        <Link
          href="/register"
          className="font-medium text-primary underline-offset-4 hover:underline"
        >
          {t('auth.login.createAccount')}
        </Link>
      </p>
    </div>
  );
}
