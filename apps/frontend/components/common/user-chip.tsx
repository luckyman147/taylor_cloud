'use client';

import * as React from 'react';
import { LogOut } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useTranslations } from '@/lib/i18n';
import { apiFetch } from '@/lib/api/client';
import { resetSessionCache, useSession } from '@/lib/auth/session';
import { getProfile } from '@/lib/api/profile';

const AVATAR_COLORS = [
  'bg-red-500',
  'bg-blue-500',
  'bg-green-500',
  'bg-yellow-500',
  'bg-purple-500',
  'bg-pink-500',
];

/** Header identity: profile photo (initial-letter fallback) + display name +
 * sign-out. Hidden until a session user exists (auth-disabled shows nothing). */
export function UserChip(): React.JSX.Element | null {
  const { t } = useTranslations();
  const session = useSession();
  const [profile, setProfile] = React.useState<{
    name: string | null;
    avatar: string | null;
  } | null>(null);

  React.useEffect(() => {
    if (!session?.user) return;
    let cancelled = false;
    getProfile()
      .then((bundle) => {
        if (cancelled) return;
        setProfile({ name: bundle.profile.name ?? null, avatar: bundle.profile.avatar ?? null });
      })
      .catch(() => {
        // Profile is optional here — fall back to the session username.
      });
    return () => {
      cancelled = true;
    };
  }, [session?.user]);

  if (!session?.user) return null;

  const displayName = profile?.name?.trim() || session.user.username;
  const color = AVATAR_COLORS[displayName.charCodeAt(0) % AVATAR_COLORS.length];

  const handleLogout = async () => {
    try {
      await apiFetch('/auth/logout', { method: 'POST' });
    } catch {
      // Still clear the local session — the cookie may already be gone.
    } finally {
      resetSessionCache();
      window.location.assign('/login');
    }
  };

  return (
    <div className="flex items-center gap-3">
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-full border border-ink text-white">
          {profile?.avatar ? (
            <img src={profile.avatar} alt={displayName} className="h-full w-full object-cover" />
          ) : (
            <span className={`flex h-full w-full items-center justify-center ${color}`}>
              <span className="text-sm font-bold uppercase">{displayName.charAt(0)}</span>
            </span>
          )}
        </span>
        <span className="hidden max-w-40 truncate text-sm font-bold uppercase text-ink md:block">
          {displayName}
        </span>
      </div>
      <span className="h-8 w-px bg-[#e6e3dc]" aria-hidden="true" />
      <Button
        variant="outline"
        size="sm"
        onClick={handleLogout}
        className="border-ink text-xs uppercase"
      >
        <LogOut className="mr-1 h-3.5 w-3.5" />
        {t('auth.session.signOut')}
      </Button>
    </div>
  );
}
