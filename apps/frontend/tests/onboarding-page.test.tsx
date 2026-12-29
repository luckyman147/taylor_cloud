import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { OnboardingPage } from '@/components/onboarding/onboarding-page';

const h = vi.hoisted(() => ({
  push: vi.fn(),
  getProfile: vi.fn(),
  updateProfile: vi.fn(),
  fetchLlmConfig: vi.fn(),
  fetchApiKeyStatus: vi.fn(),
  updateApiKeys: vi.fn(),
  updateLlmConfig: vi.fn(),
  testLlmConnection: vi.fn(),
  fetchEmailConfig: vi.fn(),
  updateEmailConfig: vi.fn(),
  refreshStatus: vi.fn(),
  retryProcessing: vi.fn(),
  status: {
    status: 'setup_required' as const,
    llm_configured: false,
    llm_healthy: false,
    has_master_resume: false,
    database_stats: {
      total_resumes: 0,
      total_jobs: 0,
      total_improvements: 0,
      has_master_resume: false,
    },
  },
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: h.push }),
}));
vi.mock('@/lib/i18n', () => ({ useTranslations: () => ({ t: (key: string) => key }) }));
vi.mock('@/lib/context/status-cache', () => ({
  useStatusCache: () => ({
    status: h.status,
    refreshStatus: h.refreshStatus,
    incrementResumes: vi.fn(),
    setHasMasterResume: vi.fn(),
  }),
}));
vi.mock('@/lib/api/profile', () => ({
  getProfile: h.getProfile,
  updateProfile: h.updateProfile,
}));
vi.mock('@/lib/api/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api/config')>();
  return {
    ...actual,
    fetchLlmConfig: h.fetchLlmConfig,
    fetchApiKeyStatus: h.fetchApiKeyStatus,
    updateApiKeys: h.updateApiKeys,
    updateLlmConfig: h.updateLlmConfig,
    testLlmConnection: h.testLlmConnection,
  };
});
vi.mock('@/lib/api/email', () => ({
  fetchEmailConfig: h.fetchEmailConfig,
  updateEmailConfig: h.updateEmailConfig,
}));
vi.mock('@/lib/api/resume', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api/resume')>();
  return {
    ...actual,
    retryProcessing: h.retryProcessing,
  };
});
vi.mock('@/components/profile/github-import-button', () => ({
  GitHubImportButton: ({ onImported }: { onImported: () => void }) => (
    <button type="button" onClick={() => onImported()}>
      github-import
    </button>
  ),
}));
vi.mock('@/components/dashboard/resume-upload-dialog', () => ({
  ResumeUploadDialog: ({
    trigger,
    onUploadComplete,
    onProcessingFailed,
    open,
  }: {
    trigger: React.ReactNode;
    onUploadComplete?: (id: string) => void;
    onProcessingFailed?: (id: string) => void;
    open?: boolean;
    onOpenChange?: (open: boolean) => void;
  }) => (
    <div>
      {trigger}
      {open && <div data-testid="mock-upload-dialog">mock-upload-dialog</div>}
      <button type="button" onClick={() => onUploadComplete?.('resume-1')}>
        simulate-upload
      </button>
      {onProcessingFailed && (
        <button type="button" onClick={() => onProcessingFailed('resume-1')}>
          simulate-stored
        </button>
      )}
    </div>
  ),
}));

const EMPTY_PROFILE = {
  name: null,
  title: null,
  email: null,
  phone: null,
  location: null,
  website: null,
  linkedin: null,
  github: null,
  summary: null,
};

function setDraft(draft: Record<string, unknown>) {
  localStorage.setItem('onboarding_draft', JSON.stringify(draft));
}

function readDraft(): Record<string, unknown> | null {
  const raw = localStorage.getItem('onboarding_draft');
  return raw ? (JSON.parse(raw) as Record<string, unknown>) : null;
}

describe('OnboardingPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    h.status.llm_configured = false;
    h.status.has_master_resume = false;
    h.getProfile.mockResolvedValue({ profile: EMPTY_PROFILE });
    h.updateProfile.mockResolvedValue({});
    h.fetchLlmConfig.mockResolvedValue({
      provider: 'openai',
      model: 'gpt-5-nano-2025-08-07',
      api_base: null,
      reasoning_effort: '',
    });
    h.fetchApiKeyStatus.mockResolvedValue({
      providers: [{ provider: 'openai', configured: true }],
    });
    h.updateApiKeys.mockResolvedValue({});
    h.updateLlmConfig.mockResolvedValue({});
    h.testLlmConnection.mockResolvedValue({
      healthy: true,
      provider: 'openai',
      model: 'gpt-5-nano-2025-08-07',
      error: null,
    });
    h.fetchEmailConfig.mockResolvedValue({
      sender_email: null,
      smtp_host: null,
      smtp_port: 587,
      use_tls: true,
      has_password: false,
    });
    h.updateEmailConfig.mockResolvedValue({});
    h.refreshStatus.mockResolvedValue(undefined);
    h.retryProcessing.mockResolvedValue({
      message: 'Resume processing succeeded on retry',
      request_id: 'req-1',
      resume_id: 'resume-1',
      processing_status: 'ready',
      is_master: true,
    });
  });

  it('opens on the import cards with the LLM notice for a fresh install', async () => {
    render(<OnboardingPage />);
    expect(await screen.findByText('onboarding.welcome.cv.title')).toBeInTheDocument();
    expect(screen.getByText('onboarding.welcome.linkedin.title')).toBeInTheDocument();
    expect(screen.getByText('onboarding.welcome.llmNotice')).toBeInTheDocument();
    expect(screen.getByText('onboarding.welcome.manualLink')).toBeInTheDocument();
    expect(screen.queryByText('onboarding.welcome.saveContinue')).not.toBeInTheDocument();
  });

  it('skip persists the skipped flag and leaves the wizard', async () => {
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByText('onboarding.skip'));
    expect(localStorage.getItem('onboarding_skipped')).toBe('true');
    expect(localStorage.getItem('onboarding_draft')).toBeNull();
    // completeProfile() awaits before the push — the flag is posted first.
    await waitFor(() => expect(h.push).toHaveBeenCalledWith('/dashboard'));
  });

  it('both import cards open the upload dialog directly — no LLM detour', async () => {
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'onboarding.welcome.cv.action' }));
    expect(screen.queryByText('onboarding.llm.title')).not.toBeInTheDocument();
    fireEvent.click(
      await screen.findByRole('button', { name: 'onboarding.welcome.linkedin.action' })
    );
    expect(screen.queryByText('onboarding.llm.title')).not.toBeInTheDocument();
    expect(screen.getByText('onboarding.welcome.cv.title')).toBeInTheDocument();
    expect(readDraft()).toBeNull();
  });

  it('a stored upload whose parse failed routes to the LLM step keeping the resume', async () => {
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'onboarding.welcome.cv.action' }));
    fireEvent.click(screen.getAllByText('simulate-stored')[0]);
    expect(await screen.findByText('onboarding.llm.title')).toBeInTheDocument();
    expect(readDraft()).toMatchObject({
      step: 'llm',
      resumeId: 'resume-1',
      needsParse: true,
    });
  });

  it('after the provider saves, the deferred CV parse retries and lands on the review form', async () => {
    setDraft({ step: 'llm', resumeId: 'resume-1', needsParse: true });
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'onboarding.llm.saveContinue' }));
    expect(await screen.findByText('onboarding.welcome.title')).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: 'onboarding.welcome.saveContinue' })
    ).toBeInTheDocument();
    expect(screen.getByText('onboarding.welcome.importedBanner')).toBeInTheDocument();
    expect(h.retryProcessing).toHaveBeenCalledWith('resume-1');
    expect(readDraft()).toMatchObject({ step: 'welcome', llmDone: true });
    expect(readDraft()?.needsParse).toBeUndefined();
  });

  it('the provider step explains the stored upload while it waits for a provider', async () => {
    setDraft({ step: 'llm', resumeId: 'resume-1', needsParse: true });
    render(<OnboardingPage />);
    expect(await screen.findByText('onboarding.llm.parsePendingNotice')).toBeInTheDocument();
    expect(
      await screen.findByRole('button', { name: 'onboarding.llm.saveContinue' })
    ).toBeInTheDocument();
  });

  it('the provider step stays quiet when no upload is pending', async () => {
    setDraft({ step: 'llm' });
    render(<OnboardingPage />);
    expect(await screen.findByText('onboarding.llm.title')).toBeInTheDocument();
    expect(screen.queryByText('onboarding.llm.parsePendingNotice')).not.toBeInTheDocument();
  });

  it('a deferred parse that fails again keeps the provider step up with an error', async () => {
    h.retryProcessing.mockResolvedValue({
      message: 'Retry processing failed',
      request_id: 'req-2',
      resume_id: 'resume-1',
      processing_status: 'failed',
      is_master: true,
    });
    setDraft({ step: 'llm', resumeId: 'resume-1', needsParse: true });
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'onboarding.llm.saveContinue' }));
    expect(await screen.findByText('onboarding.llm.parseRetryFailed')).toBeInTheDocument();
    expect(screen.queryByText('onboarding.welcome.title')).not.toBeInTheDocument();
    expect(readDraft()?.llmDone).toBeUndefined();
    expect(readDraft()).toMatchObject({ resumeId: 'resume-1', needsParse: true });
  });

  it('with an LLM configured, card clicks stay on the first page', async () => {
    h.status.llm_configured = true;
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'onboarding.welcome.cv.action' }));
    expect(await screen.findByText('onboarding.welcome.title')).toBeInTheDocument();
    expect(readDraft()).toBeNull();
  });

  it('an upload flips to the review form with the imported banner and draft flags', async () => {
    h.status.llm_configured = true;
    render(<OnboardingPage />);
    fireEvent.click(screen.getAllByText('simulate-upload')[0]);
    expect(
      await screen.findByRole('button', { name: 'onboarding.welcome.saveContinue' })
    ).toBeInTheDocument();
    expect(screen.getByText('onboarding.welcome.importedBanner')).toBeInTheDocument();
    expect(localStorage.getItem('master_resume_id')).toBe('resume-1');
    expect(readDraft()).toMatchObject({ profileDone: true, resumeId: 'resume-1' });
  });

  it('the manual link opens the blank form without any API call', async () => {
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByText('onboarding.welcome.manualLink'));
    expect(
      await screen.findByRole('button', { name: 'onboarding.welcome.saveContinue' })
    ).toBeInTheDocument();
    expect(h.updateProfile).not.toHaveBeenCalled();
  });

  it('saves the about-you profile and advances to the LLM step', async () => {
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByText('onboarding.welcome.manualLink'));
    const save = await screen.findByRole('button', { name: 'onboarding.welcome.saveContinue' });
    fireEvent.click(save);
    expect(await screen.findByText('onboarding.llm.title')).toBeInTheDocument();
    expect(h.updateProfile).toHaveBeenCalledWith(
      expect.objectContaining({ name: null, summary: null })
    );
    expect(readDraft()).toMatchObject({ profileDone: true });
  });

  it('can skip the about-you step without calling the API', async () => {
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByText('onboarding.welcome.manualLink'));
    fireEvent.click(await screen.findByText('onboarding.welcome.skipStep'));
    expect(await screen.findByText('onboarding.llm.title')).toBeInTheDocument();
    expect(h.updateProfile).not.toHaveBeenCalled();
  });

  it('saves an already-configured LLM provider and advances to the resume step', async () => {
    setDraft({ step: 'llm' });
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'onboarding.llm.saveContinue' }));
    expect(await screen.findByText('onboarding.resume.title')).toBeInTheDocument();
    expect(h.updateLlmConfig).toHaveBeenCalledWith(
      expect.objectContaining({ provider: 'openai', model: 'gpt-5-nano-2025-08-07' })
    );
    expect(h.updateApiKeys).not.toHaveBeenCalled();
    expect(h.refreshStatus).toHaveBeenCalled();
  });

  it('stores a newly typed API key in the key vault, not the config', async () => {
    h.fetchApiKeyStatus.mockResolvedValue({ providers: [] });
    setDraft({ step: 'llm' });
    render(<OnboardingPage />);
    fireEvent.change(await screen.findByLabelText('settings.llmConfiguration.apiKeyLabel'), {
      target: { value: 'sk-test-123' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'onboarding.llm.saveContinue' }));
    expect(await screen.findByText('onboarding.resume.title')).toBeInTheDocument();
    expect(h.updateApiKeys).toHaveBeenCalledTimes(1);
    expect(h.updateLlmConfig).toHaveBeenCalledWith(
      expect.not.objectContaining({ api_key: 'sk-test-123' })
    );
  });

  it('goes back from the LLM step to the first page', async () => {
    setDraft({ step: 'llm' });
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'common.back' }));
    expect(await screen.findByText('onboarding.welcome.title')).toBeInTheDocument();
  });

  it('skips already-complete steps after a CV import', async () => {
    h.status.llm_configured = true;
    setDraft({ step: 'welcome', profileDone: true, resumeId: 'resume-1' });
    render(<OnboardingPage />);
    // ResumeId in the draft opens the review form directly.
    expect(
      await screen.findByRole('button', { name: 'onboarding.welcome.saveContinue' })
    ).toBeInTheDocument();
    expect(screen.getByText('onboarding.welcome.importedBanner')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'onboarding.welcome.saveContinue' }));
    // LLM configured + master exists → straight to integrations.
    expect(await screen.findByText('onboarding.integrations.title')).toBeInTheDocument();
  });

  it('restores a stored draft (OAuth return lands on the right step)', async () => {
    setDraft({ step: 'integrations', profileDone: true, llmDone: true });
    render(<OnboardingPage />);
    expect(await screen.findByText('onboarding.integrations.title')).toBeInTheDocument();
    expect(screen.getByText('github-import')).toBeInTheDocument();
  });

  it('offers both resume paths and only unlocks Continue after a master exists', async () => {
    setDraft({ step: 'resume' });
    render(<OnboardingPage />);
    expect(await screen.findByText('resumeWizard.entry.upload.title')).toBeInTheDocument();
    expect(screen.getByText('resumeWizard.entry.wizard.title')).toBeInTheDocument();

    const continueBtn = screen.getByRole('button', { name: 'onboarding.resume.continue' });
    expect(continueBtn).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: 'resumeWizard.entry.wizard.action' }));
    expect(h.push).toHaveBeenCalledWith('/resume-wizard?from=onboarding');

    fireEvent.click(screen.getByText('simulate-upload'));
    expect(screen.getByRole('button', { name: 'onboarding.resume.continue' })).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: 'onboarding.resume.continue' }));
    expect(await screen.findByText('onboarding.integrations.title')).toBeInTheDocument();
  });

  it('advances from integrations to the done checklist', async () => {
    setDraft({ step: 'integrations', profileDone: true, llmDone: true });
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'onboarding.integrations.finish' }));
    expect(await screen.findByText('onboarding.done.title')).toBeInTheDocument();
    expect(screen.getByText('onboarding.done.profile')).toBeInTheDocument();
  });

  it('finish marks onboarding completed, clears the draft and returns to the dashboard', async () => {
    setDraft({ step: 'done', profileDone: true, llmDone: true });
    render(<OnboardingPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'onboarding.done.goDashboard' }));
    expect(localStorage.getItem('onboarding_completed')).toBe('true');
    expect(localStorage.getItem('onboarding_draft')).toBeNull();
    // completeProfile() awaits before the push — the flag is posted first.
    await waitFor(() => expect(h.push).toHaveBeenCalledWith('/dashboard'));
  });
});
