'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Image from 'next/image';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useTranslations } from '@/lib/i18n';
import { apiFetch } from '@/lib/api/client';
import { resetSessionCache, safeNextPath, useSession } from '@/lib/auth/session';

const USERNAME_RE = /^[a-z0-9_]{3,32}$/;

export default function RegisterPage() {
  const { t } = useTranslations();
  const router = useRouter();
  const session = useSession();
  const [email, setEmail] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  // Verification-gated signup (backend decides via platform SMTP): the form
  // is replaced by a "check your email" panel until the link is clicked.
  const [verificationSent, setVerificationSent] = useState(false);
  const [sentTo, setSentTo] = useState('');
  const [resendState, setResendState] = useState<'idle' | 'sending' | 'sent'>('idle');

  const nextPath =
    typeof window === 'undefined' ? '/dashboard' : safeNextPath(window.location.search);

  // Already signed in (or auth disabled) → don't show a signup form; an
  // unfinished profile heads to the wizard first (explicit ?next= wins).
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

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    if (!USERNAME_RE.test(username.trim().toLowerCase())) {
      setError(t('auth.register.usernameHint'));
      return;
    }
    if (password.length < 12) {
      setError(t('auth.register.passwordHint'));
      return;
    }
    if (password !== confirm) {
      setError(t('auth.register.passwordMismatch'));
      return;
    }
    setSubmitting(true);
    try {
      const res = await apiFetch('/auth/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, username, password }),
      });
      if (res.ok) {
        const body = (await res.json().catch(() => null)) as {
          requires_verification?: boolean;
          user?: { is_completed?: boolean } | null;
        } | null;
        if (body?.requires_verification) {
          setSentTo(email);
          setVerificationSent(true);
          return;
        }
        resetSessionCache();
        router.push(
          session?.auth_enabled && body?.user?.is_completed === false && nextPath === '/dashboard'
            ? '/onboarding'
            : nextPath
        );
        return;
      }
      if (res.status === 409) setError(t('auth.register.conflict'));
      else if (res.status === 429) setError(t('auth.errors.rateLimited'));
      else if (res.status === 422) setError(t('auth.register.usernameHint'));
      else setError(t('auth.errors.generic'));
    } catch {
      setError(t('auth.errors.network'));
    } finally {
      setSubmitting(false);
    }
  };

  const onResend = async () => {
    setError(null);
    setResendState('sending');
    try {
      const res = await apiFetch('/auth/resend-verification', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: sentTo }),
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

  return (
    <div className="flex flex-col gap-7">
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

      <div className="space-y-2">
        <h1 className="text-4xl font-bold uppercase leading-none tracking-tight text-ink">
          {verificationSent ? t('auth.register.verificationTitle') : t('auth.register.title')}
        </h1>
        {!verificationSent && (
          <p className="text-xs uppercase tracking-wide text-ink-soft">
            {t('auth.register.subtitle')}
          </p>
        )}
      </div>

      {verificationSent ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-[#e6e3dc] bg-paper-tint px-4 py-3 text-sm text-ink-soft">
            {t('auth.register.verificationBody', { email: sentTo })}
          </div>
          {error && (
            <p
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
            >
              {error}
            </p>
          )}
          {resendState === 'sent' && (
            <p className="text-sm text-ink-soft">{t('auth.resend.sent')}</p>
          )}
          <Button
            type="button"
            onClick={onResend}
            disabled={resendState === 'sending'}
            className="w-full"
          >
            {resendState === 'sending' ? t('common.loading') : t('auth.resend.button')}
          </Button>
          <Button
            type="button"
            variant="outline"
            className="w-full"
            onClick={() => router.push('/login')}
          >
            {t('auth.register.backToLogin')}
          </Button>
        </div>
      ) : (
        <form onSubmit={onSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label
              htmlFor="email"
              className="text-xs font-bold uppercase tracking-wider text-ink-soft"
            >
              {t('auth.register.email')}
            </Label>
            <Input
              id="email"
              name="email"
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder={t('auth.login.identifierPlaceholder')}
              className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
              required
            />
          </div>
          <div className="space-y-2">
            <Label
              htmlFor="username"
              className="text-xs font-bold uppercase tracking-wider text-ink-soft"
            >
              {t('auth.register.username')}
            </Label>
            <Input
              id="username"
              name="username"
              autoComplete="username"
              value={username}
              onChange={(e) => setUsername(e.target.value.toLowerCase())}
              placeholder="jane_doe"
              className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
              aria-describedby="username-hint"
              required
            />
            <p id="username-hint" className="text-xs text-ink-soft">
              {t('auth.register.usernameHint')}
            </p>
          </div>
          <div className="space-y-2">
            <Label
              htmlFor="password"
              className="text-xs font-bold uppercase tracking-wider text-ink-soft"
            >
              {t('auth.register.password')}
            </Label>
            <Input
              id="password"
              name="password"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              aria-describedby="password-hint"
              className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
              required
            />
            <p id="password-hint" className="text-xs text-ink-soft">
              {t('auth.register.passwordHint')}
            </p>
          </div>
          <div className="space-y-2">
            <Label
              htmlFor="confirm"
              className="text-xs font-bold uppercase tracking-wider text-ink-soft"
            >
              {t('auth.register.confirmPassword')}
            </Label>
            <Input
              id="confirm"
              name="confirm"
              type="password"
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              className="rounded-2xl border-[#e6e3dc] bg-white focus:border-[#e6e3dc] focus:ring-primary/20"
              required
            />
          </div>

          {error && (
            <p
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
            >
              {error}
            </p>
          )}

          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting ? t('common.loading') : t('auth.register.submit')}
          </Button>
        </form>
      )}

      {!verificationSent && (
        <p className="mt-6 text-center text-sm text-ink-soft">
          {t('auth.register.haveAccount')}{' '}
          <Link href="/login" className="font-medium text-primary hover:underline">
            {t('auth.register.signIn')}
          </Link>
        </p>
      )}
    </div>
  );
}
