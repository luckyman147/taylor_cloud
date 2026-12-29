'use client';

import React, { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { useTranslations } from '@/lib/i18n';
import { apiFetch } from '@/lib/api/client';
import { retryProcessing } from '@/lib/api/resume';
import { useStatusCache } from '@/lib/context/status-cache';
import { markSessionCompleted, useSession } from '@/lib/auth/session';
import { StepShell } from '@/components/onboarding/step-shell';
import { WelcomeStep } from '@/components/onboarding/steps/welcome-step';
import { LlmStep } from '@/components/onboarding/steps/llm-step';
import { ResumeStep } from '@/components/onboarding/steps/resume-step';
import { IntegrationsStep } from '@/components/onboarding/steps/integrations-step';
import { DoneStep } from '@/components/onboarding/steps/done-step';
import {
  ONBOARDING_STEPS,
  markOnboardingCompleted,
  markOnboardingSkipped,
  readOnboardingDraft,
  writeOnboardingDraft,
  type OnboardingDraft,
  type OnboardingStep,
} from '@/lib/onboarding';

const STEP_META: Record<OnboardingStep, { kicker: string; title: string; description: string }> = {
  welcome: {
    kicker: 'onboarding.welcome.kicker',
    title: 'onboarding.welcome.title',
    description: 'onboarding.welcome.description',
  },
  llm: {
    kicker: 'onboarding.llm.kicker',
    title: 'onboarding.llm.title',
    description: 'onboarding.llm.description',
  },
  resume: {
    kicker: 'onboarding.resume.kicker',
    title: 'onboarding.resume.title',
    description: 'onboarding.resume.description',
  },
  integrations: {
    kicker: 'onboarding.integrations.kicker',
    title: 'onboarding.integrations.title',
    description: 'onboarding.integrations.description',
  },
  done: {
    kicker: 'onboarding.done.kicker',
    title: 'onboarding.done.title',
    description: 'onboarding.done.description',
  },
};

const BACK_TARGET: Partial<Record<OnboardingStep, OnboardingStep>> = {
  llm: 'welcome',
  resume: 'llm',
  integrations: 'resume',
};

export function OnboardingPage() {
  const { t } = useTranslations();
  const router = useRouter();
  const { status } = useStatusCache();
  const session = useSession();
  const [step, setStep] = useState<OnboardingStep>('welcome');
  const [draft, setDraft] = useState<OnboardingDraft>({ step: 'welcome' });
  const [hydrated, setHydrated] = useState(false);
  // Resume-owner kick runs at most once — re-checking after uploads would
  // yank users out mid-flow on a session refresh.
  const kickedRef = useRef(false);

  // Restore the draft after mount (OAuth redirects / AI-wizard detours land
  // back here with the wizard mid-flow).
  useEffect(() => {
    const stored = readOnboardingDraft();
    if (stored) {
      setDraft(stored);
      setStep(stored.step);
    }
    setHydrated(true);
  }, []);

  /** Persist the finished/skipped profile server-side (plan A-6), best effort. */
  const completeProfile = async (): Promise<void> => {
    if (!session?.auth_enabled) return; // auth off — nothing durable to set
    try {
      const res = await apiFetch('/auth/onboarding/complete', { method: 'POST' });
      if (res.ok) markSessionCompleted();
    } catch {
      // Network blip: has_resume/is_completed rules keep redirects stable;
      // the POST retries on the next visit to the wizard.
    }
  };

  // Resume owners skip the wizard entirely (plan A-6 decision 2): flag the
  // profile complete, patch the cached session, land on the dashboard.
  useEffect(() => {
    if (!hydrated || kickedRef.current) return;
    if (!session?.auth_enabled || !session.user) return;
    if (!session.has_resume) return;
    kickedRef.current = true;
    void completeProfile().then(() => router.replace('/dashboard'));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hydrated, session, router]);

  const commit = (patch: Partial<OnboardingDraft>, nextStep?: OnboardingStep) => {
    setDraft((prev) => {
      const next: OnboardingDraft = {
        ...prev,
        ...patch,
        ...(nextStep ? { step: nextStep } : {}),
      };
      writeOnboardingDraft(next);
      return next;
    });
    if (nextStep) setStep(nextStep);
  };

  const goTo = (next: OnboardingStep) => commit({}, next);

  // Skip steps whose work is already done (a CV import on page 1 can satisfy
  // the profile AND master-resume requirements in one shot).
  const nextIncomplete = (d: OnboardingDraft): OnboardingStep => {
    if (!d.llmDone && !status?.llm_configured) return 'llm';
    if (!d.resumeId && !status?.has_master_resume) return 'resume';
    return 'integrations';
  };

  const handleSkipSetup = async () => {
    markOnboardingSkipped();
    // Await the server flag before navigating: pushing first would let the
    // gate re-evaluate against a stale is_completed=false and bounce back.
    await completeProfile();
    router.push('/dashboard');
  };

  const handleFinish = async () => {
    markOnboardingCompleted();
    await completeProfile();
    router.push('/dashboard');
  };

  if (!hydrated) return null;

  const stepIndex = ONBOARDING_STEPS.indexOf(step);
  const meta = STEP_META[step];
  const onBack = BACK_TARGET[step] ? () => goTo(BACK_TARGET[step] as OnboardingStep) : undefined;

  const renderStep = () => {
    switch (step) {
      case 'welcome':
        return (
          <WelcomeStep
            onBack={onBack}
            initialForm={Boolean(draft.profileDone || draft.resumeId)}
            imported={Boolean(draft.resumeId) && !draft.needsParse}
            onUploaded={(resumeId) => commit({ profileDone: true, resumeId })}
            onUploadStored={(resumeId) => commit({ resumeId, needsParse: true }, 'llm')}
            onContinue={(saved) => {
              const patch: Partial<OnboardingDraft> = saved ? { profileDone: true } : {};
              commit(patch, nextIncomplete({ ...draft, ...patch }));
            }}
          />
        );
      case 'llm':
        return (
          <LlmStep
            onBack={onBack}
            pendingParse={Boolean(draft.needsParse && draft.resumeId)}
            onContinue={async () => {
              const patch: Partial<OnboardingDraft> = { llmDone: true, needsParse: undefined };
              if (draft.needsParse && draft.resumeId) {
                // Provider just saved — finish the parse deferred at upload
                // time (the file is already stored server-side).
                const parsed = await retryProcessing(draft.resumeId).catch(() => null);
                if (!parsed || parsed.processing_status !== 'ready') {
                  throw new Error(t('onboarding.llm.parseRetryFailed'));
                }
                commit(patch);
                goTo('welcome'); // review the auto-filled profile
                return;
              }
              commit(patch, nextIncomplete({ ...draft, ...patch }));
            }}
          />
        );
      case 'resume':
        return (
          <ResumeStep
            onBack={onBack}
            onContinue={() => goTo('integrations')}
            onUploaded={(resumeId) => commit({ resumeId })}
          />
        );
      case 'integrations':
        return (
          <IntegrationsStep
            onBack={onBack}
            gmailDone={Boolean(draft.gmailDone)}
            githubDone={Boolean(draft.githubDone)}
            onGmailSaved={() => commit({ gmailDone: true })}
            onGithubImported={() => commit({ githubDone: true })}
            onContinue={() => goTo('done')}
          />
        );
      case 'done':
        return <DoneStep draft={draft} onDone={handleFinish} />;
    }
  };

  return (
    <div className="flex flex-1 flex-col items-center justify-center px-4 py-8 md:py-12">
      <div className="mb-6 flex w-full max-w-3xl items-center justify-between gap-3">
        <span className="text-sm font-bold uppercase tracking-[0.3em] text-ink">Taylor</span>
        <div className="flex items-center gap-3">
          <span className="text-xs font-bold uppercase tracking-wider text-steel-grey">
            {t('onboarding.stepOf', { current: stepIndex + 1, total: ONBOARDING_STEPS.length })}
          </span>
          {step !== 'done' && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={handleSkipSetup}
              className="rounded-full text-xs"
            >
              {t('onboarding.skip')}
            </Button>
          )}
        </div>
      </div>

      <StepShell
        stepNumber={stepIndex + 1}
        totalSteps={ONBOARDING_STEPS.length}
        kicker={t(meta.kicker)}
        title={t(meta.title)}
        description={t(meta.description)}
      >
        {renderStep()}
      </StepShell>
    </div>
  );
}
