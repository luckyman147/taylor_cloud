'use client';

import React from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Check, Loader2 } from 'lucide-react';
import { PasswordStrengthIndicator } from './password-strength-indicator';
import { usePasswordChange } from './use-password-change';

interface Props {
  hasPassword: boolean;
  totpEnabled: boolean;
  onSuccess: () => void;
}

export function PasswordChangeCard({ hasPassword, totpEnabled, onSuccess }: Props) {
  const {
    currentPassword, setCurrentPassword, newPassword, setNewPassword,
    confirmPassword, setConfirmPassword, passwordCode, setPasswordCode,
    busy, currentVerified, verifyingCurrent, message, evaluation, canSubmit,
    verifyCurrent, onSubmit,
  } = usePasswordChange({ hasPassword, totpEnabled, onSuccess });

  return (
    <section className="rounded-2xl border border-[#e6e3dc] bg-card p-6 shadow-sw-sm space-y-4">
      <div>
        <h3 className="text-sm font-semibold text-foreground">{hasPassword ? 'Change Password' : 'Set Password'}</h3>
        <p className="text-xs text-muted-foreground">{hasPassword ? 'Update account password with pre-flight check.' : 'OAuth account: set a password for direct login.'}</p>
      </div>
      <form onSubmit={onSubmit} className="space-y-3">
        {hasPassword && (
          <div className="space-y-1">
            <Label htmlFor="current-pwd" className="text-xs">Current Password</Label>
            <div className="flex gap-2">
              <Input id="current-pwd" type="password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} className="h-8 text-xs" required />
              <Button type="button" variant="outline" size="sm" onClick={verifyCurrent} disabled={verifyingCurrent || !currentPassword || currentVerified} className="shrink-0 h-8 text-xs">
                {verifyingCurrent ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : currentVerified ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : 'Verify'}
              </Button>
            </div>
          </div>
        )}
        <div className="space-y-1"><Label htmlFor="new-pwd" className="text-xs">New Password</Label><Input id="new-pwd" type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} className="h-8 text-xs" required /><PasswordStrengthIndicator evaluation={evaluation} /></div>
        <div className="space-y-1"><Label htmlFor="confirm-pwd" className="text-xs">Confirm Password</Label><Input id="confirm-pwd" type="password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} className="h-8 text-xs" required /></div>
        {totpEnabled && (
          <div className="space-y-1"><Label htmlFor="twofa-code" className="text-xs">2FA Code</Label><Input id="twofa-code" value={passwordCode} onChange={(e) => setPasswordCode(e.target.value)} className="h-8 text-xs" placeholder="6-digit code" required /></div>
        )}
        {message && <p className={`text-xs ${message.kind === 'error' ? 'text-destructive' : 'text-emerald-600'}`}>{message.text}</p>}
        <Button type="submit" size="sm" disabled={busy || !canSubmit} className="h-8 text-xs">{busy ? <Loader2 className="w-3.5 h-3.5 mr-1 animate-spin" /> : null} {hasPassword ? 'Change Password' : 'Set Password'}</Button>
      </form>
    </section>
  );
}
