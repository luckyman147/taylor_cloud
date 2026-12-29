import { describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useProfileImport } from '@/components/profile/import/use-profile-import';
import * as profileApi from '@/lib/api/profile';

describe('useProfileImport', () => {
  const notConfiguredMsg = 'This action cannot proceed. Please set your LLM provider first.';

  it('blocks triggerUpload and sets error when llmConfigured is false', () => {
    const { result } = renderHook(() =>
      useProfileImport({
        llmConfigured: false,
        onImportSuccess: vi.fn(),
        notConfiguredMessage: notConfiguredMsg,
      })
    );

    act(() => {
      result.current.triggerUpload();
    });

    expect(result.current.error).toBe(notConfiguredMsg);
    expect(result.current.isLlmError).toBe(true);
  });

  it('blocks handleFileSelect when llmConfigured is false', async () => {
    const importSpy = vi.spyOn(profileApi, 'importProfilePreview');
    const { result } = renderHook(() =>
      useProfileImport({
        llmConfigured: false,
        onImportSuccess: vi.fn(),
        notConfiguredMessage: notConfiguredMsg,
      })
    );

    const fakeFile = new File(['dummy'], 'resume.pdf', { type: 'application/pdf' });
    const fakeEvent = { target: { files: [fakeFile], value: 'resume.pdf' } } as unknown as React.ChangeEvent<HTMLInputElement>;

    await act(async () => {
      await result.current.handleFileSelect(fakeEvent);
    });

    expect(importSpy).not.toHaveBeenCalled();
    expect(result.current.error).toBe(notConfiguredMsg);
    expect(result.current.isLlmError).toBe(true);
    expect(fakeEvent.target.value).toBe('');
    importSpy.mockRestore();
  });

  it('calls importProfilePreview and onSuccess when llmConfigured is true', async () => {
    const dummyBundle = { profile: {}, skills: [], certifications: [], education: [], projects: [], achievements: [] } as unknown as profileApi.ProfileBundle;
    const importSpy = vi.spyOn(profileApi, 'importProfilePreview').mockResolvedValue(dummyBundle);
    const onSuccess = vi.fn();
    const { result } = renderHook(() =>
      useProfileImport({
        llmConfigured: true,
        onImportSuccess: onSuccess,
        notConfiguredMessage: notConfiguredMsg,
      })
    );

    const fakeFile = new File(['dummy'], 'resume.pdf', { type: 'application/pdf' });
    const fakeEvent = { target: { files: [fakeFile], value: 'resume.pdf' } } as unknown as React.ChangeEvent<HTMLInputElement>;

    await act(async () => {
      await result.current.handleFileSelect(fakeEvent);
    });

    expect(importSpy).toHaveBeenCalledWith(fakeFile);
    expect(onSuccess).toHaveBeenCalledWith(dummyBundle);
    expect(result.current.error).toBeNull();
    importSpy.mockRestore();
  });

  it('flags isLlmError when API error mentions provider or settings', async () => {
    const importSpy = vi.spyOn(profileApi, 'importProfilePreview').mockRejectedValue(
      new Error('Please set your LLM provider first in Settings → AI.')
    );
    const { result } = renderHook(() =>
      useProfileImport({
        llmConfigured: true,
        onImportSuccess: vi.fn(),
        notConfiguredMessage: notConfiguredMsg,
      })
    );

    const fakeFile = new File(['dummy'], 'resume.pdf', { type: 'application/pdf' });
    const fakeEvent = { target: { files: [fakeFile], value: 'resume.pdf' } } as unknown as React.ChangeEvent<HTMLInputElement>;

    await act(async () => {
      await result.current.handleFileSelect(fakeEvent);
    });

    expect(result.current.isLlmError).toBe(true);
    expect(result.current.error).toContain('Please set your LLM provider');
    importSpy.mockRestore();
  });
});
