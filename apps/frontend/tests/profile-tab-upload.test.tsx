import { describe, expect, it, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { ProfileTab } from '@/components/profile/profile-tab';
import type { ProfileBundle } from '@/lib/api/profile';

const mockUseStatusCache = vi.fn();

vi.mock('@/lib/context/status-cache', () => ({
  useStatusCache: () => mockUseStatusCache(),
}));

vi.mock('@/lib/i18n', () => ({
  useTranslations: () => ({
    t: (key: string) => {
      const msgs: Record<string, string> = {
        'profile.form.provision': 'Provision',
        'profile.form.seedFromMaster': 'Import from master resume',
        'profile.form.uploadDesktop': 'Upload from desktop',
        'profile.import.llmNotConfigured': 'This action cannot proceed. Please set your LLM provider first.',
        'profile.import.goToSettings': 'Go to Settings → AI',
      };
      return msgs[key] || key;
    },
  }),
}));

vi.mock('@/lib/api/profile', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/api/profile')>();
  return {
    ...actual,
    getProfileSuggestions: vi.fn().mockResolvedValue({ suggestions: [] }),
    importProfilePreview: vi.fn(),
  };
});

describe('ProfileTab LLM upload guard', () => {
  const dummyBundle: ProfileBundle = {
    profile: {
      profile_id: '1',
      name: 'Jane Doe',
      title: 'Engineer',
      email: 'jane@example.com',
      phone: null,
      location: null,
      website: null,
      linkedin: null,
      github: null,
      summary: null,
      avatar: null,
      email_signature: null,
      career_goals: [],
      target_roles: [],
      target_locations: [],
      target_salary_min: null,
      target_salary_max: null,
      source_resume_id: null,
      source_resume_title: null,
      work_experience: [],
      languages: [],
      awards: [],
      created_at: '',
      updated_at: '',
    },
    skills: [],
    certifications: [],
    education: [],
    projects: [],
    achievements: [],
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('shows unconfigured alert with settings link when user clicks upload and LLM is not configured', () => {
    mockUseStatusCache.mockReturnValue({
      status: { llm_configured: false },
    });

    render(<ProfileTab bundle={dummyBundle} onProfileSaved={vi.fn()} />);

    const uploadBtn = screen.getByRole('button', { name: /Upload from desktop/i });
    fireEvent.click(uploadBtn);

    expect(
      screen.getByText('This action cannot proceed. Please set your LLM provider first.')
    ).toBeInTheDocument();

    const link = screen.getByRole('link', { name: /Go to Settings → AI/i });
    expect(link).toHaveAttribute('href', '/settings');
  });
});
