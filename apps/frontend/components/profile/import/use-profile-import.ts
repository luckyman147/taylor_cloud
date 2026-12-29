import { useCallback, useRef, useState } from 'react';
import { importProfilePreview, type ProfileBundle } from '@/lib/api/profile';

export interface UseProfileImportOptions {
  llmConfigured: boolean;
  onImportSuccess: (preview: ProfileBundle) => void;
  notConfiguredMessage: string;
}

export interface UseProfileImportResult {
  fileInputRef: React.RefObject<HTMLInputElement | null>;
  importingPreview: boolean;
  error: string | null;
  isLlmError: boolean;
  triggerUpload: () => void;
  handleFileSelect: (e: React.ChangeEvent<HTMLInputElement>) => Promise<void>;
  clearError: () => void;
}

function isLlmErrorMessage(msg: string): boolean {
  const lower = msg.toLowerCase();
  return lower.includes('llm') || lower.includes('provider') || lower.includes('settings');
}

export function useProfileImport({
  llmConfigured,
  onImportSuccess,
  notConfiguredMessage,
}: UseProfileImportOptions): UseProfileImportResult {
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [importingPreview, setImportingPreview] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isLlmError, setIsLlmError] = useState(false);

  const clearError = useCallback(() => {
    setError(null);
    setIsLlmError(false);
  }, []);

  const triggerUpload = useCallback(() => {
    if (!llmConfigured) {
      setError(notConfiguredMessage);
      setIsLlmError(true);
      return;
    }
    clearError();
    fileInputRef.current?.click();
  }, [llmConfigured, notConfiguredMessage, clearError]);

  const handleFileSelect = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;
      e.target.value = '';

      if (!llmConfigured) {
        setError(notConfiguredMessage);
        setIsLlmError(true);
        return;
      }

      setImportingPreview(true);
      clearError();

      try {
        const preview = await importProfilePreview(file);
        onImportSuccess(preview);
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        setError(message);
        setIsLlmError(isLlmErrorMessage(message));
      } finally {
        setImportingPreview(false);
      }
    },
    [llmConfigured, notConfiguredMessage, onImportSuccess, clearError]
  );

  return {
    fileInputRef,
    importingPreview,
    error,
    isLlmError,
    triggerUpload,
    handleFileSelect,
    clearError,
  };
}
