import { cookies } from 'next/headers';

import { ResumePreviewProvider } from '@/components/common/resume_previewer_context';
import { StatusCacheProvider } from '@/lib/context/status-cache';
import { LanguageProvider } from '@/lib/context/language-context';
import { LocalizedErrorBoundary } from '@/components/common/error-boundary';
import { OnboardingGate } from '@/components/onboarding/onboarding-gate';
import { ACCESS_COOKIE, REFRESH_COOKIE } from '@/lib/auth/gate';
import { verifyAccessJwt } from '@/lib/auth/jwt';
import { UserKeyProvider } from '@/lib/auth/user-key-provider';

/** Verified uid for the localStorage namespace, or null (auth off / anonymous). */
async function currentUid(): Promise<string | null> {
  // Must mirror the middleware flag (auth plan §12): auth disabled ⇒ the raw
  // legacy keys stay in use, even if a stale cookie lingers.
  if (process.env.AUTH_ENABLED === 'false') return null;
  const store = await cookies();
  const claims = await verifyAccessJwt(
    store.get(ACCESS_COOKIE)?.value,
    process.env.AUTH_JWT_SECRET || ''
  );
  if (!claims) return null;
  // Full sessions only — a partial (2FA-pending) visit never reaches these pages,
  // and the refresh cookie is what distinguishes a complete login (§4.1).
  if (!store.has(REFRESH_COOKIE)) return null;
  return claims.sub;
}

export default async function DefaultLayout({ children }: { children: React.ReactNode }) {
  const uid = await currentUid();
  return (
    <UserKeyProvider uid={uid}>
      <StatusCacheProvider>
        <LanguageProvider>
          <ResumePreviewProvider>
            <LocalizedErrorBoundary>
              <OnboardingGate>
                <main className="min-h-screen flex flex-col">{children}</main>
              </OnboardingGate>
            </LocalizedErrorBoundary>
          </ResumePreviewProvider>
        </LanguageProvider>
      </StatusCacheProvider>
    </UserKeyProvider>
  );
}
