import React from 'react';
import { useTranslations } from '@/lib/i18n';

/** Small "Last used" tag shown on the login page next to the method that
 * succeeded last time (readable `rm_last_login` cookie). */
export function LastUsedPill({ className }: { className?: string }): React.JSX.Element {
  const { t } = useTranslations();
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full border border-ink bg-ink px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-white ${className ?? ''}`}
    >
      {t('auth.login.lastUsed')}
    </span>
  );
}
