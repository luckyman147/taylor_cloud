'use client';

import React from 'react';
import { useTranslations } from '@/lib/i18n';
import type { EmailAccount } from '@/lib/api/email/types';

interface SenderAccountSelectorProps {
  accounts: EmailAccount[];
  selectedAccountId: string | null;
  onChange: (id: string) => void;
  disabled?: boolean;
}

export function SenderAccountSelector({
  accounts,
  selectedAccountId,
  onChange,
  disabled,
}: SenderAccountSelectorProps) {
  const { t } = useTranslations();

  if (accounts.length === 0) return null;

  return (
    <div className="flex flex-col gap-1.5 text-xs">
      <label className="font-medium text-muted-foreground">
        {t('settings.emailAccounts.senderAccountLabel')}
      </label>
      <select
        value={selectedAccountId || ''}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        aria-label={t('settings.emailAccounts.senderAccountLabel')}
        className="h-8 rounded-md border border-input bg-background px-2.5 text-xs focus:ring-1 focus:ring-primary disabled:opacity-50"
      >
        {accounts.map((acc) => (
          <option key={acc.account_id} value={acc.account_id}>
            {acc.display_name ? `${acc.display_name} (${acc.email})` : acc.email}
            {acc.is_default ? ` — ${t('settings.emailAccounts.defaultBadge')}` : ''}
          </option>
        ))}
      </select>
    </div>
  );
}
