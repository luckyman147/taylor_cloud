import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { OnboardingGate } from '@/components/onboarding/onboarding-gate';

type FakeSession = {
  auth_enabled: boolean;
  google_enabled: boolean;
  user: {
    user_id: string;
    username: string;
    email: string;
    role: string;
    status: string;
    totp_enabled: boolean;
    is_completed: boolean;
  } | null;
  has_resume: boolean;
} | null;

const ANON_AUTH_OFF: NonNullable<FakeSession> = {
  auth_enabled: false,
  google_enabled: false,
  user: null,
  has_resume: false,
};

const h = vi.hoisted(() => ({
  replace: vi.fn(),
  session: null as unknown,
  state: {
    pathname: '/' as string,
    isLoading: false,
    status: {
      status: 'setup_required' as string,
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
  },
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace: h.replace }),
  usePathname: () => h.state.pathname,
}));

vi.mock('@/lib/context/status-cache', () => ({
  useStatusCache: () => ({ status: h.state.status, isLoading: h.state.isLoading }),
}));

vi.mock('@/lib/auth/session', () => ({
  useSession: () => h.session,
}));

const authOnUser = (isCompleted: boolean, hasResume = false): FakeSession => ({
  auth_enabled: true,
  google_enabled: false,
  user: {
    user_id: 'u1',
    username: 'owner',
    email: 'owner@localhost',
    role: 'owner',
    status: 'active',
    totp_enabled: false,
    is_completed: isCompleted,
  },
  has_resume: hasResume,
});

describe('OnboardingGate', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    h.session = ANON_AUTH_OFF; // legacy (auth-off) identity by default
    h.state.pathname = '/';
    h.state.isLoading = false;
    h.state.status = {
      status: 'setup_required',
      llm_configured: false,
      llm_healthy: false,
      has_master_resume: false,
      database_stats: {
        total_resumes: 0,
        total_jobs: 0,
        total_improvements: 0,
        has_master_resume: false,
      },
    };
  });

  it('redirects to /onboarding on a fresh, unconfigured install', async () => {
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    await waitFor(() => expect(h.replace).toHaveBeenCalledWith('/onboarding'));
  });

  it('redirects when only the LLM is missing (master exists)', async () => {
    h.state.status = { ...h.state.status, llm_configured: false, has_master_resume: true };
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    await waitFor(() => expect(h.replace).toHaveBeenCalledWith('/onboarding'));
  });

  it('does not redirect once setup is complete', async () => {
    h.state.status = {
      ...h.state.status,
      status: 'ready',
      llm_configured: true,
      has_master_resume: true,
    };
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    await waitFor(() => expect(h.state.status.llm_configured).toBe(true));
    expect(h.replace).not.toHaveBeenCalled();
  });

  it('does not redirect after the user completed the wizard', async () => {
    localStorage.setItem('onboarding_completed', 'true');
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    expect(h.replace).not.toHaveBeenCalled();
  });

  it('does not redirect after the user skipped the wizard', async () => {
    localStorage.setItem('onboarding_skipped', 'true');
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    expect(h.replace).not.toHaveBeenCalled();
  });

  it('never bounces the exempt routes (wizard detours)', async () => {
    h.state.pathname = '/resume-wizard';
    const { rerender } = render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    expect(h.replace).not.toHaveBeenCalled();

    h.state.pathname = '/builder';
    rerender(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(h.replace).not.toHaveBeenCalled();
  });

  it('redirects from regular app pages like /dashboard', async () => {
    h.state.pathname = '/dashboard';
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    await waitFor(() => expect(h.replace).toHaveBeenCalledWith('/onboarding'));
  });

  it('waits while status is still loading', async () => {
    h.state.isLoading = true;
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    expect(h.replace).not.toHaveBeenCalled();
  });

  it('waits while the session snapshot is still loading (no bounce)', async () => {
    h.session = null;
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    expect(h.replace).not.toHaveBeenCalled();
  });

  it('auth on + unfinished profile redirects even with a stale completed flag', async () => {
    localStorage.setItem('onboarding_completed', 'true'); // stale browser flag
    h.session = authOnUser(false);
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    await waitFor(() => expect(h.replace).toHaveBeenCalledWith('/onboarding'));
  });

  it('auth on + server-completed profile never redirects (localStorage ignored)', async () => {
    h.session = authOnUser(true);
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    expect(h.replace).not.toHaveBeenCalled();
  });

  it('auth on + resume owner never redirects, even if unfinished', async () => {
    h.session = authOnUser(false, true);
    render(
      <OnboardingGate>
        <div>app-content</div>
      </OnboardingGate>
    );
    expect(await screen.findByText('app-content')).toBeInTheDocument();
    expect(h.replace).not.toHaveBeenCalled();
  });
});
