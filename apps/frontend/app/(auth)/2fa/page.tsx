'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import Image from 'next/image';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useTranslations } from '@/lib/i18n';
import { apiFetch } from '@/lib/api/client';
import { resetSessionCache, safeNextPath, useSession } from '@/lib/auth/session';

export default function TwoFactorPage() {
  const { t } = useTranslations();
  const router = useRouter();
  const session = useSession();
  const [code, setCode] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const nextPath =
    typeof window === 'undefined' ? '/dashboard' : safeNextPath(window.location.search);

  // Full session (already verified) or auth off → nothing to do here.
  useEffect(() => {
    if (!session) return;
    if (!session.auth_enabled || session.user) {
      router.replace(nextPath);
    }
  }, [session, router, nextPath]);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await apiFetch('/auth/2fa/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code }),
      });
      if (res.ok) {
        resetSessionCache();
        router.push(nextPath);
        return;
      }
      if (res.status === 401) {
        const body = (await res.json().catch(() => null)) as { detail?: string } | null;
        if (body?.detail === 'Not authenticated') {
          // Partial session expired or no session at all — restart login.
          router.replace('/login');
          return;
        }
        setError(t('auth.twoFa.invalidCode'));
      } else if (res.status === 429) {
        setError(t('auth.errors.rateLimited'));
      } else {
        setError(t('auth.errors.generic'));
      }
    } catch {
      setError(t('auth.errors.network'));
    } finally {
      setSubmitting(false);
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
          {t('auth.twoFa.title')}
        </h1>
        <p className="text-xs uppercase tracking-wide text-ink-soft">{t('auth.twoFa.subtitle')}</p>
      </div>

      <form onSubmit={onSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label
            htmlFor="code"
            className="text-xs font-bold uppercase tracking-wider text-ink-soft"
          >
            {t('auth.twoFa.code')}
          </Label>
          <Input
            id="code"
            name="code"
            ref={inputRef}
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value.trim())}
            placeholder={t('auth.twoFa.codePlaceholder')}
            className="rounded-2xl border-[#e6e3dc] bg-center text-center text-lg tracking-[0.4em] focus:border-[#e6e3dc] focus:ring-primary/20"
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
          {submitting ? t('common.loading') : t('auth.twoFa.submit')}
        </Button>
      </form>

      <p className="mt-6 text-center text-sm text-ink-soft">
        <Link href="/login" className="font-medium text-primary hover:underline">
          {t('auth.twoFa.backToLogin')}
        </Link>
      </p>
    </div>
  );
}
