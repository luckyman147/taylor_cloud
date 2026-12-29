import { lsGet, lsRemove, lsSet } from '@/lib/storage';
// First-run onboarding flags + draft persistence.
//
// All state lives in localStorage (string 'true' flags, JSON draft) following
// the repo convention used by `company_approval_dismissed_*`. Helpers are
// SSR-safe: without a window they report "settled" so server renders never
// trigger a redirect.

export type OnboardingStep = 'welcome' | 'llm' | 'resume' | 'integrations' | 'done';

/** Which first-page import card the user picked (before/while the LLM detour). */
export type OnboardingImportSource = 'cv' | 'linkedin';

export const ONBOARDING_STEPS: OnboardingStep[] = [
  'welcome',
  'llm',
  'resume',
  'integrations',
  'done',
];

export interface OnboardingDraft {
  step: OnboardingStep;
  /** About-you step was saved (not skipped). */
  profileDone?: boolean;
  /** LLM provider saved. */
  llmDone?: boolean;
  /** Master resume created (id stored like the dashboard's master_resume_id). */
  resumeId?: string | null;
  /** Gmail credentials saved. */
  gmailDone?: boolean;
  /** GitHub connected / projects imported. */
  githubDone?: boolean;
  /** First-page upload was stored but its AI parse failed (no provider yet):
   *  the wizard detours to the LLM step and retries the parse after saving. */
  needsParse?: boolean;
}

export const ONBOARDING_COMPLETED_KEY = 'onboarding_completed';
export const ONBOARDING_SKIPPED_KEY = 'onboarding_skipped';
export const ONBOARDING_DRAFT_KEY = 'onboarding_draft';

const hasWindow = (): boolean => typeof window !== 'undefined';

function isOnboardingStep(value: unknown): value is OnboardingStep {
  return typeof value === 'string' && (ONBOARDING_STEPS as string[]).includes(value);
}

/** True once the user finished OR explicitly skipped setup (or during SSR). */
export function isOnboardingSettled(): boolean {
  if (!hasWindow()) return true;
  return lsGet(ONBOARDING_COMPLETED_KEY) === 'true' || lsGet(ONBOARDING_SKIPPED_KEY) === 'true';
}

/**
 * Whether the wizard should auto-open for this status: core setup incomplete
 * (no LLM provider or no master resume) AND not already settled.
 *
 * Server truth wins when provided (plan A-6 redirect rules):
 * - `hasResume === true`  → never offer (resume owners skip the wizard);
 * - `isCompleted === true` → never offer (profile finished, localStorage
 *   flags irrelevant — they only ever *add* certainty);
 * - `isCompleted === false` → offer on core-incomplete alone, ignoring the
 *   localStorage settles (a fresh account must see the wizard even if a
 *   stale flag lingers from another user of the same browser);
 * - flags omitted (anonymous / auth disabled) → legacy localStorage rule.
 */
export function shouldOfferOnboarding(
  status: { llm_configured: boolean; has_master_resume: boolean } | null | undefined,
  isCompleted?: boolean,
  hasResume?: boolean
): boolean {
  if (!status) return false;
  if (hasResume === true || isCompleted === true) return false;
  if (isCompleted === false) {
    return !status.llm_configured || !status.has_master_resume;
  }
  if (isOnboardingSettled()) return false;
  return !status.llm_configured || !status.has_master_resume;
}

export function markOnboardingCompleted(): void {
  if (!hasWindow()) return;
  lsSet(ONBOARDING_COMPLETED_KEY, 'true');
  lsRemove(ONBOARDING_DRAFT_KEY);
}

export function markOnboardingSkipped(): void {
  if (!hasWindow()) return;
  lsSet(ONBOARDING_SKIPPED_KEY, 'true');
  lsRemove(ONBOARDING_DRAFT_KEY);
}

/** Clear every flag/draft — used by "Run setup again" and the DB reset flow. */
export function resetOnboarding(): void {
  if (!hasWindow()) return;
  lsRemove(ONBOARDING_COMPLETED_KEY);
  lsRemove(ONBOARDING_SKIPPED_KEY);
  lsRemove(ONBOARDING_DRAFT_KEY);
}

export function readOnboardingDraft(): OnboardingDraft | null {
  if (!hasWindow()) return null;
  try {
    const raw = lsGet(ONBOARDING_DRAFT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<OnboardingDraft>;
    if (!isOnboardingStep(parsed.step)) return null;
    return { ...parsed, step: parsed.step };
  } catch {
    return null;
  }
}

export function writeOnboardingDraft(draft: OnboardingDraft): void {
  if (!hasWindow()) return;
  try {
    lsSet(ONBOARDING_DRAFT_KEY, JSON.stringify(draft));
  } catch {
    // Storage full/quota — the wizard still works without draft persistence.
  }
}

export function clearOnboardingDraft(): void {
  if (!hasWindow()) return;
  lsRemove(ONBOARDING_DRAFT_KEY);
}
