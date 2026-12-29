'use client';

import React, { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { CheckCircle2, Upload, Bot, Sparkles } from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { useStatusCache } from '@/lib/context/status-cache';
import { ResumeUploadDialog } from '@/components/dashboard/resume-upload-dialog';
import { StepActions } from '@/components/onboarding/step-shell';
import { lsSet } from '@/lib/storage';

interface ResumeStepProps {
  onContinue: () => void;
  onBack?: () => void;
  /** Called when an upload finished — page persists resumeId into the draft. */
  onUploaded: (resumeId: string) => void;
}

export function ResumeStep({ onContinue, onBack, onUploaded }: ResumeStepProps) {
  const { t } = useTranslations();
  const router = useRouter();
  const { status, incrementResumes, setHasMasterResume } = useStatusCache();
  const [uploadedId, setUploadedId] = useState<string | null>(null);

  const hasMaster = status?.has_master_resume ?? false;
  const done = hasMaster || Boolean(uploadedId);

  const handleUploadComplete = (resumeId: string) => {
    // Mirror the dashboard's post-upload bookkeeping (dashboard/page.tsx).
    lsSet('master_resume_id', resumeId);
    setHasMasterResume(true);
    incrementResumes();
    setUploadedId(resumeId);
    onUploaded(resumeId);
  };

  if (done) {
    return (
      <div className="grid gap-4">
        <p className="flex items-center gap-2 rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm font-bold uppercase tracking-wider text-green-700">
          <CheckCircle2 className="h-5 w-5 shrink-0" />
          {t('onboarding.resume.already')}
        </p>
        <StepActions>
          <Button onClick={onContinue} className="rounded-full">
            {t('onboarding.resume.continue')}
          </Button>
          {onBack && (
            <Button type="button" variant="ghost" onClick={onBack} className="rounded-full">
              {t('common.back')}
            </Button>
          )}
        </StepActions>
      </div>
    );
  }

  return (
    <div className="grid gap-4">
      <div className="grid gap-4 md:grid-cols-2">
        {/* Upload an existing resume */}
        <section className="flex min-h-56 flex-col border border-[#e6e3dc] bg-white p-5">
          <div className="mb-4 flex h-12 w-12 items-center justify-center border border-[#e6e3dc] bg-background">
            <Upload className="h-6 w-6 text-black" aria-hidden="true" />
          </div>
          <p className="text-xs font-bold uppercase tracking-wider text-steel-grey">
            {t('resumeWizard.entry.upload.kicker')}
          </p>
          <h3 className="mt-2 text-xl font-bold leading-tight">
            {t('resumeWizard.entry.upload.title')}
          </h3>
          <p className="mt-2 text-sm text-steel-grey">
            {t('resumeWizard.entry.upload.description')}
          </p>
          <div className="mt-auto pt-4">
            <ResumeUploadDialog
              defaultAsMaster
              onUploadComplete={handleUploadComplete}
              trigger={
                <Button variant="outline" className="w-full">
                  {t('resumeWizard.entry.upload.action')}
                </Button>
              }
            />
          </div>
        </section>

        {/* Build with the AI wizard */}
        <section className="flex min-h-56 flex-col border border-[#e6e3dc] bg-white p-5 shadow-sm">
          <div className="mb-4 flex h-12 w-12 items-center justify-center border border-[#e6e3dc] bg-primary text-white">
            <Bot className="h-6 w-6" aria-hidden="true" />
          </div>
          <p className="text-xs font-bold uppercase tracking-wider text-primary">
            {t('resumeWizard.entry.wizard.kicker')}
          </p>
          <h3 className="mt-2 text-xl font-bold leading-tight">
            {t('resumeWizard.entry.wizard.title')}
          </h3>
          <p className="mt-2 text-sm text-steel-grey">
            {t('resumeWizard.entry.wizard.description')}
          </p>
          <div className="mt-auto pt-4">
            <Button
              className="w-full"
              onClick={() => router.push('/resume-wizard?from=onboarding')}
            >
              {t('resumeWizard.entry.wizard.action')}
            </Button>
          </div>
        </section>
      </div>

      <p className="flex items-start gap-2 rounded-xl border border-[#e6e3dc] bg-paper-tint px-3 py-2 text-xs text-steel-grey">
        <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />
        {t('onboarding.resume.seedHint')}
      </p>

      {uploadedId && (
        <p className="flex items-center gap-2 rounded-xl border border-green-200 bg-green-50 px-3 py-2 text-xs font-bold uppercase tracking-wider text-green-700">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          {t('onboarding.resume.uploaded')}
        </p>
      )}

      <StepActions>
        <Button onClick={onContinue} disabled={!done} className="rounded-full">
          {t('onboarding.resume.continue')}
        </Button>
        {onBack && (
          <Button type="button" variant="ghost" onClick={onBack} className="rounded-full">
            {t('common.back')}
          </Button>
        )}
      </StepActions>
    </div>
  );
}
