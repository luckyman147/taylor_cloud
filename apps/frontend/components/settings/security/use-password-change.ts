'use client';

import { useState } from 'react';
import { apiFetch } from '@/lib/api/client';
import { evaluatePassword } from '@/lib/utils/password-rules';

interface UsePasswordChangeProps {
  hasPassword: boolean;
  totpEnabled: boolean;
  onSuccess: () => void;
}

export function usePasswordChange({ hasPassword, totpEnabled, onSuccess }: UsePasswordChangeProps) {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [passwordCode, setPasswordCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [currentVerified, setCurrentVerified] = useState(false);
  const [verifyingCurrent, setVerifyingCurrent] = useState(false);
  const [message, setMessage] = useState<{ kind: 'success' | 'error'; text: string } | null>(null);

  const evaluation = evaluatePassword(newPassword, hasPassword ? currentPassword : undefined);
  const canSubmit = evaluation.isValid && newPassword === confirmPassword && (!hasPassword || currentVerified);

  const verifyCurrent = async () => {
    if (!currentPassword) return;
    setVerifyingCurrent(true);
    setMessage(null);
    try {
      const res = await apiFetch('/auth/password/verify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: currentPassword }),
      });
      if (res.ok) {
        const body = (await res.json()) as { valid: boolean };
        if (body.valid) {
          setCurrentVerified(true);
        } else {
          setCurrentVerified(false);
          setMessage({ kind: 'error', text: 'Current password is incorrect' });
        }
      }
    } catch {
      setMessage({ kind: 'error', text: 'Network error verifying password' });
    } finally {
      setVerifyingCurrent(false);
    }
  };

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage(null);
    if (!canSubmit) return;
    setBusy(true);
    try {
      const res = await apiFetch('/auth/password', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          current_password: hasPassword ? currentPassword : null,
          new_password: newPassword,
          ...(totpEnabled && passwordCode ? { code: passwordCode } : {}),
        }),
      });
      if (res.ok) {
        setMessage({ kind: 'success', text: hasPassword ? 'Password changed successfully' : 'Password set successfully' });
        setCurrentPassword('');
        setNewPassword('');
        setConfirmPassword('');
        setPasswordCode('');
        setCurrentVerified(false);
        onSuccess();
      } else {
        const body = (await res.json().catch(() => null)) as { detail?: string } | null;
        setMessage({ kind: 'error', text: body?.detail || 'Failed to update password' });
      }
    } catch {
      setMessage({ kind: 'error', text: 'Network error updating password' });
    } finally {
      setBusy(false);
    }
  };

  return {
    currentPassword, setCurrentPassword,
    newPassword, setNewPassword,
    confirmPassword, setConfirmPassword,
    passwordCode, setPasswordCode,
    busy, currentVerified, verifyingCurrent,
    message, evaluation, canSubmit,
    verifyCurrent, onSubmit,
  };
}
