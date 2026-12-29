'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import Image from 'next/image';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { useTranslations } from '@/lib/i18n';
import { apiFetch } from '@/lib/api/client';

type Status = 'verifying' | 'success' | 'invalid' | 'missing' | 'failed';

export default function VerifyEmailPage() {
  const { t } = useTranslations();
  const router = useRouter();
  const [status, setStatus] = useState<Status>('verifying');
  const started = useRef(false);

  // The token arrives as ?token=… from the emailed link. window.location
  // avoids the useSearchParams Suspense boundary; this page is client-only.
  // `started` guards React strict-mode's double effect invocation.
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const token = new URLSearchParams(window.location.search).get('token');
    if (!token) {
      setStatus('missing');
      return;
    }
    (async () => {
      try {
        const res = await apiFetch('/auth/verify-email', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token }),
        });
        if (res.ok) setStatus('success');
        else setStatus(res.status === 400 ? 'invalid' : 'failed');
      } catch {
        setStatus('failed');
      }
    })();
  }, []);

  const bodyKey =
    status === 'verifying'
      ? 'auth.verifyEmail.verifying'
      : status === 'success'
        ? 'auth.verifyEmail.successBody'
        : status === 'invalid'
          ? 'auth.verifyEmail.invalid'
          : status === 'missing'
            ? 'auth.verifyEmail.missing'
            : 'auth.verifyEmail.failed';

  const showError = status === 'invalid' || status === 'missing' || status === 'failed';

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
          {status === 'success'
            ? t('auth.verifyEmail.successTitle')
            : t('auth.verifyEmail.title')}
        </h1>
        {!showError && <p className="text-xs uppercase tracking-wide text-ink-soft">{t(bodyKey)}</p>}
      </header>

      {status === 'success' && (
        <Button className="w-full rounded-xl transition-transform duration-150 active:scale-[0.98]" onClick={() => router.push('/login')}>
          {t('auth.verifyEmail.signIn')}
        </Button>
      )}

      {showError && (
        <div className="flex flex-col gap-3">
          <p
            role="alert"
            className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700"
          >
            {t(bodyKey)}
          </p>
          <div className="flex gap-3">
            <Button
              variant="outline"
              className="flex-1 rounded-xl"
              onClick={() => router.push('/login')}
            >
              {t('auth.login.submit')}
            </Button>
            <Button
              variant="outline"
              className="flex-1 rounded-xl"
              onClick={() => router.push('/register')}
            >
              {t('auth.login.createAccount')}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
