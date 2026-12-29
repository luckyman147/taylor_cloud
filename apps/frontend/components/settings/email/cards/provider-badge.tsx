'use client';

import React from 'react';
import type { EmailProviderType } from '@/lib/api/email/types';

interface ProviderBadgeProps {
  provider: EmailProviderType;
}

const PROVIDER_CONFIG: Record<
  EmailProviderType,
  { label: string; bg: string; text: string; border: string }
> = {
  outlook: {
    label: 'Microsoft Outlook',
    bg: 'bg-sky-50 dark:bg-sky-950/40',
    text: 'text-sky-700 dark:text-sky-300',
    border: 'border-sky-200 dark:border-sky-800',
  },
  gmail: {
    label: 'Gmail',
    bg: 'bg-rose-50 dark:bg-rose-950/40',
    text: 'text-rose-700 dark:text-rose-300',
    border: 'border-rose-200 dark:border-rose-800',
  },
  smtp: {
    label: 'Custom SMTP',
    bg: 'bg-stone-50 dark:bg-stone-900',
    text: 'text-stone-700 dark:text-stone-300',
    border: 'border-stone-200 dark:border-stone-700',
  },
};

export function ProviderBadge({ provider }: ProviderBadgeProps) {
  const conf = PROVIDER_CONFIG[provider] || PROVIDER_CONFIG.smtp;

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${conf.bg} ${conf.text} ${conf.border}`}
    >
      {conf.label}
    </span>
  );
}
