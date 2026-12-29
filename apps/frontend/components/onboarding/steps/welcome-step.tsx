'use client';

import React, { useEffect, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  Loader2,
  AlertCircle,
  CheckCircle2,
  Upload,
  Linkedin,
  FileText,
  Sparkles,
} from 'lucide-react';
import { useTranslations } from '@/lib/i18n';
import { useStatusCache } from '@/lib/context/status-cache';
import { getProfile, updateProfile } from '@/lib/api/profile';
import { ResumeUploadDialog } from '@/components/dashboard/resume-upload-dialog';
import { StepActions } from '@/components/onboarding/step-shell';
import type { OnboardingImportSource } from '@/lib/onboarding';
import { lsSet } from '@/lib/storage';

interface WelcomeStepProps {
  /** Called after save (saved=true) or step skip (saved=false). */
  onContinue: (saved: boolean) => void;
  onBack?: () => void;
  /** An upload finished — page persists profileDone + resumeId into the draft. */
  onUploaded: (resumeId: string) => void;
  /** Upload stored but AI parse failed (no provider yet) — page routes to the
   *  LLM step; the parse retries automatically once the provider is saved. */
  onUploadStored: (resumeId: string) => void;
  /** Draft already holds profile data (or a resume) — open straight on the form. */
  initialForm: boolean;
  /** A CV was imported this onboarding — show the success banner above the form. */
  imported: boolean;
}

type AboutYouForm = {
  name: string;
  title: string;
  email: string;
  phone: string;
  location: string;
  website: string;
  linkedin: string;
  github: string;
  summary: string;
};

const EMPTY_FORM: AboutYouForm = {
  name: '',
  title: '',
  email: '',
  phone: '',
  location: '',
  website: '',
  linkedin: '',
  github: '',
  summary: '',
};

function emptyToNull(value: string): string | null {
  return value.trim() === '' ? null : value.trim();
}

export function WelcomeStep({
  onContinue,
  onBack,
  onUploaded,
  onUploadStored,
  initialForm,
  imported,
}: WelcomeStepProps) {
  const { t } = useTranslations();
  const { status, setHasMasterResume, incrementResumes } = useStatusCache();
  const llmConfigured = Boolean(status?.llm_configured);

  const [mode, setMode] = useState<'choice' | 'form'>(initialForm ? 'form' : 'choice');
  const [dialogSource, setDialogSource] = useState<OnboardingImportSource | null>(null);

  const [form, setForm] = useState<AboutYouForm>(EMPTY_FORM);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Prefill the form whenever it becomes visible (manual entry, review after
  // import, or coming back from a later step).
  useEffect(() => {
    if (mode !== 'form') return;
    let cancelled = false;
    setLoading(true);
    getProfile()
      .then((bundle) => {
        if (cancelled) return;
        const p = bundle.profile;
        setForm({
          name: p.name ?? '',
          title: p.title ?? '',
          email: p.email ?? '',
          phone: p.phone ?? '',
          location: p.location ?? '',
          website: p.website ?? '',
          linkedin: p.linkedin ?? '',
          github: p.github ?? '',
          summary: p.summary ?? '',
        });
      })
      .catch(() => {
        // Empty profile / backend hiccup — the form just starts blank.
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [mode]);

  const handleUploadComplete = (resumeId: string) => {
    // Mirror the dashboard/resume-step post-upload bookkeeping.
    lsSet('master_resume_id', resumeId);
    setHasMasterResume(true);
    incrementResumes();
    onUploaded(resumeId);
    setMode('form');
  };

  const handleSave = async () => {
    setSaving(true);
    setError(null);
    try {
      await updateProfile({
        name: emptyToNull(form.name),
        title: emptyToNull(form.title),
        email: emptyToNull(form.email),
        phone: emptyToNull(form.phone),
        location: emptyToNull(form.location),
        website: emptyToNull(form.website),
        linkedin: emptyToNull(form.linkedin),
        github: emptyToNull(form.github),
        summary: emptyToNull(form.summary),
      });
      onContinue(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const fields = [
    ['name', t('profile.form.name')],
    ['title', t('profile.form.title')],
    ['email', t('profile.form.email')],
    ['phone', t('profile.form.phone')],
    ['location', t('profile.form.location')],
    ['website', t('profile.form.website')],
    ['linkedin', t('profile.form.linkedin')],
    ['github', t('profile.form.github')],
  ] as const;

  const renderImportCard = (source: OnboardingImportSource) => {
    const copy =
      source === 'cv'
        ? {
            kicker: t('onboarding.welcome.cv.kicker'),
            title: t('onboarding.welcome.cv.title'),
            description: t('onboarding.welcome.cv.description'),
            action: t('onboarding.welcome.cv.action'),
            Icon: FileText,
            iconClass: 'border-[#e6e3dc] bg-background',
            iconColor: 'text-black',
          }
        : {
            kicker: t('onboarding.welcome.linkedin.kicker'),
            title: t('onboarding.welcome.linkedin.title'),
            description: t('onboarding.welcome.linkedin.description'),
            action: t('onboarding.welcome.linkedin.action'),
            Icon: Linkedin,
            iconClass: 'border-[#e6e3dc] bg-ink',
            iconColor: 'text-white',
          };

    const action = (
      <ResumeUploadDialog
        defaultAsMaster
        onUploadComplete={handleUploadComplete}
        onProcessingFailed={onUploadStored}
        open={dialogSource === source}
        onOpenChange={(open) => setDialogSource(open ? source : null)}
        trigger={
          <Button className="w-full rounded-full">
            <Upload className="mr-2 h-4 w-4" />
            {copy.action}
          </Button>
        }
      />
    );

    return (
      <section
        key={source}
        className="flex min-h-56 flex-col border border-[#e6e3dc] bg-white p-5 shadow-sm"
      >
        <div className={`mb-4 flex h-12 w-12 items-center justify-center border ${copy.iconClass}`}>
          <copy.Icon className={`h-6 w-6 ${copy.iconColor}`} aria-hidden="true" />
        </div>
        <p className="text-xs font-bold uppercase tracking-wider text-steel-grey">{copy.kicker}</p>
        <h3 className="mt-2 text-xl font-bold leading-tight">{copy.title}</h3>
        <p className="mt-2 text-sm text-steel-grey">{copy.description}</p>
        <div className="mt-auto pt-4">{action}</div>
      </section>
    );
  };

  if (mode === 'choice') {
    return (
      <div className="grid gap-4">
        {!llmConfigured && (
          <p className="flex items-start gap-2 rounded-xl border border-[#e6e3dc] bg-paper-tint px-3 py-2 text-xs text-steel-grey">
            <Sparkles className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary" />
            {t('onboarding.welcome.llmNotice')}
          </p>
        )}

        <div className="grid gap-4 md:grid-cols-2">
          {renderImportCard('cv')}
          {renderImportCard('linkedin')}
        </div>

        <div className="flex justify-center pt-1">
          <button
            type="button"
            onClick={() => setMode('form')}
            className="text-sm font-bold text-primary underline-offset-4 hover:underline"
          >
            {t('onboarding.welcome.manualLink')}
          </button>
        </div>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center rounded-2xl border border-dashed border-[#e6e3dc] p-8">
        <Loader2 className="h-6 w-6 animate-spin text-steel-grey" />
      </div>
    );
  }

  return (
    <div className="grid gap-4">
      {imported && (
        <p className="flex items-center gap-2 rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm font-bold text-green-700">
          <CheckCircle2 className="h-5 w-5 shrink-0" />
          {t('onboarding.welcome.importedBanner')}
        </p>
      )}

      <p className="text-xs font-bold uppercase tracking-wide text-primary">
        {t('profile.form.personalInfo')}
      </p>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        {fields.map(([key, label]) => (
          <div key={key} className="space-y-1">
            <Label htmlFor={`onboarding-${key}`}>{label}</Label>
            <Input
              id={`onboarding-${key}`}
              value={form[key]}
              onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
            />
          </div>
        ))}
      </div>
      <div className="space-y-1">
        <Label htmlFor="onboarding-summary">{t('profile.form.summary')}</Label>
        <Textarea
          id="onboarding-summary"
          rows={3}
          value={form.summary}
          onChange={(e) => setForm((f) => ({ ...f, summary: e.target.value }))}
        />
      </div>

      {error && (
        <p className="flex items-center gap-2 rounded-xl border border-red-200 bg-[#fdf3f2] px-3 py-2 text-xs text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          {error}
        </p>
      )}

      <StepActions>
        <Button onClick={handleSave} disabled={saving} className="rounded-full">
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          {t('onboarding.welcome.saveContinue')}
        </Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => onContinue(false)}
          disabled={saving}
          className="rounded-full"
        >
          {t('onboarding.welcome.skipStep')}
        </Button>
        {onBack && (
          <Button
            type="button"
            variant="ghost"
            onClick={onBack}
            disabled={saving}
            className="rounded-full"
          >
            {t('common.back')}
          </Button>
        )}
      </StepActions>
    </div>
  );
}
