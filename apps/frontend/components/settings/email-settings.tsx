'use client';

import React from 'react';
import { Mail } from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { EmailAccountsSection } from '@/components/settings/email/email-accounts-section';

export function EmailSettings() {
  const { t } = useTranslations();

  return (
    <section className="space-y-6">
      <div className="flex items-center gap-3 border-b border-[#e6e3dc] pb-3">
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary/10">
          <Mail className="h-4 w-4 text-primary" />
        </span>
        <h2 className="text-sm font-bold uppercase tracking-wide text-ink">
          {t('settings.email.title')}
        </h2>
      </div>

      <div className="space-y-6">
        <EmailAccountsSection />
      </div>
    </section>
  );
}
