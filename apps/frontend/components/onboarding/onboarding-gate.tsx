'use client';

import { useEffect } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { useStatusCache } from '@/lib/context/status-cache';
import { useSession } from '@/lib/auth/session';
import { shouldOfferOnboarding } from '@/lib/onboarding';

// Routes that must never be bounced into the wizard:
// - /onboarding      the wizard itself
// - /resume-wizard   deep-linked "build with AI" detour from the wizard
// - /builder         reached from the AI wizard's finalize screen
// - /settings/mcp/callback + /print/*  return/print surfaces
const EXEMPT_PREFIXES = [
  '/onboarding',
  '/resume-wizard',
  '/builder',
  '/settings/mcp/callback',
  '/print',
];

/**
 * First-run gate. Sits inside StatusCacheProvider and redirects to
 * /onboarding when setup is incomplete and the user has neither finished
 * nor skipped the wizard. Skippable by design: once a flag is set this
 * never fires again (replay lives in Settings → Run setup again).
 *
 * With auth on, the server flags (`is_completed`, `has_resume`) win over
 * localStorage (plan A-6) — so the gate waits for the session snapshot
 * instead of evaluating against a not-yet-loaded identity.
 */
export function OnboardingGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { status, isLoading } = useStatusCache();
  const session = useSession();

  useEffect(() => {
    if (isLoading || !status) return;
    if (!session) return; // identity unknown yet — decide when it lands
    if (EXEMPT_PREFIXES.some((p) => pathname === p || pathname.startsWith(`${p}/`))) return;
    const serverUser = session.auth_enabled ? session.user : null;
    const isCompleted = serverUser ? serverUser.is_completed : undefined;
    const hasResume = serverUser ? session.has_resume : undefined;
    if (shouldOfferOnboarding(status, isCompleted, hasResume)) {
      router.replace('/onboarding');
    }
  }, [status, isLoading, pathname, router, session]);

  return <>{children}</>;
}
