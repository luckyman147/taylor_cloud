import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ImportUnconfiguredAlert } from '@/components/profile/import/import-unconfigured-alert';

describe('ImportUnconfiguredAlert', () => {
  it('renders error message and link to /settings', () => {
    render(
      <ImportUnconfiguredAlert
        message="This action cannot proceed. Please set your LLM provider first."
        actionLabel="Go to Settings → AI"
      />
    );

    expect(
      screen.getByText('This action cannot proceed. Please set your LLM provider first.')
    ).toBeInTheDocument();
    const link = screen.getByRole('link', { name: /Go to Settings → AI/i });
    expect(link).toHaveAttribute('href', '/settings');
  });
});
