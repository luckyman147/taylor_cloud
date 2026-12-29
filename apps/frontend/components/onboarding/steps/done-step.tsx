'use client';

import React from 'react';
import { Button } from '@/components/ui/button';
import { CheckCircle2, Circle } from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { useStatusCache } from '@/lib/context/status-cache';
import type { OnboardingDraft } from '@/lib/onboarding';
import { StepActions } from '@/components/onboarding/step-shell';

interface DoneStepProps {
  draft: OnboardingDraft;
  onDone: () => void;
}

export function DoneStep({ draft, onDone }: DoneStepProps) {
  const { t } = useTranslations();
  const { status } = useStatusCache();

  const items: Array<{ key: string; label: string; ok: boolean }> = [
    { key: 'profile', label: t('onboarding.done.profile'), ok: Boolean(draft.profileDone) },
    {
      key: 'llm',
      label: t('onboarding.done.llm'),
      ok: Boolean(status?.llm_configured || draft.llmDone),
    },
    {
      key: 'resume',
      label: t('onboarding.done.resume'),
      ok: Boolean(status?.has_master_resume || draft.resumeId),
    },
    { key: 'gmail', label: t('onboarding.done.gmail'), ok: Boolean(draft.gmailDone) },
    { key: 'github', label: t('onboarding.done.github'), ok: Boolean(draft.githubDone) },
  ];

  return (
    <div className="grid gap-4">
      <ul className="grid gap-2">
        {items.map((item) => (
          <li
            key={item.key}
            className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 ${
              item.ok ? 'border-green-200 bg-green-50' : 'border-[#e6e3dc] bg-paper-tint'
            }`}
          >
            <span className="flex items-center gap-2 text-sm font-medium text-ink">
              {item.ok ? (
                <CheckCircle2 className="h-4 w-4 shrink-0 text-green-600" />
              ) : (
                <Circle className="h-4 w-4 shrink-0 text-steel-grey" />
              )}
              {item.label}
            </span>
            <span
              className={`text-xs font-bold uppercase tracking-wider ${
                item.ok ? 'text-green-700' : 'text-steel-grey'
              }`}
            >
              {item.ok ? t('onboarding.done.configured') : t('onboarding.done.skipped')}
            </span>
          </li>
        ))}
      </ul>

      <StepActions>
        <Button onClick={onDone} className="rounded-full">
          {t('onboarding.done.goDashboard')}
        </Button>
      </StepActions>
    </div>
  );
}
