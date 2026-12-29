import React from 'react';
import { GoogleGlyph, GitHubGlyph, LinkedInGlyph } from './oauth-glyphs';
import { LastUsedPill } from './last-used-pill';
import { useTranslations } from '@/lib/i18n';
import type { LoginMethod } from '@/lib/auth/last-login';

export interface OAuthLoginButtonsProps {
  disabled?: boolean;
  lastUsed?: LoginMethod | null;
  onGoogle: () => void;
  onGitHub: () => void;
  onLinkedIn: () => void;
}

export function OAuthLoginButtons({
  disabled,
  lastUsed,
  onGoogle,
  onGitHub,
  onLinkedIn,
}: OAuthLoginButtonsProps): React.JSX.Element {
  const { t } = useTranslations();
  const btnClass =
    'group relative flex w-full items-center justify-center gap-3 rounded-xl border border-[#e6e3dc] bg-white px-4 py-2.5 text-sm font-semibold text-ink transition-all duration-200 hover:bg-paper-tint hover:shadow-sw-sm active:scale-[0.98] disabled:cursor-default disabled:opacity-60';

  return (
    <div className="flex flex-col gap-2.5">
      <button type="button" onClick={onGoogle} disabled={disabled} className={btnClass}>
        <GoogleGlyph />
        {t('auth.login.continueWithGoogle')}
        {lastUsed === 'google' && (
          <LastUsedPill className="absolute right-3 top-1/2 -translate-y-1/2" />
        )}
      </button>
      <button type="button" onClick={onGitHub} disabled={disabled} className={btnClass}>
        <GitHubGlyph />
        {t('auth.login.continueWithGithub')}
        {lastUsed === 'github' && (
          <LastUsedPill className="absolute right-3 top-1/2 -translate-y-1/2" />
        )}
      </button>
      <button type="button" onClick={onLinkedIn} disabled={disabled} className={btnClass}>
        <LinkedInGlyph />
        {t('auth.login.continueWithLinkedin')}
        {lastUsed === 'linkedin' && (
          <LastUsedPill className="absolute right-3 top-1/2 -translate-y-1/2" />
        )}
      </button>
    </div>
  );
}
