'use client';

import React, { useEffect, useState } from 'react';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { ProviderFields } from './cards/provider-fields';
import type { EmailAccount, EmailAccountCreatePayload, EmailProviderType } from '@/lib/api/email/types';

interface EmailAccountDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  account: EmailAccount | null;
  onSave: (payload: EmailAccountCreatePayload) => Promise<void>;
}

export function EmailAccountDialog({ open, onOpenChange, account, onSave }: EmailAccountDialogProps) {
  const [provider, setProvider] = useState<EmailProviderType>('outlook');
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [smtpHost, setSmtpHost] = useState('');
  const [smtpPort, setSmtpPort] = useState(587);
  const [isDefault, setIsDefault] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (account) {
      setProvider(account.provider); setEmail(account.email); setDisplayName(account.display_name);
      setPassword(''); setSmtpHost(account.smtp_host || ''); setSmtpPort(account.smtp_port || 587); setIsDefault(account.is_default);
    } else {
      setProvider('outlook'); setEmail(''); setDisplayName(''); setPassword('');
      setSmtpHost(''); setSmtpPort(587); setIsDefault(false);
    }
  }, [account, open]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      await onSave({ provider, email, display_name: displayName, password: password || undefined, smtp_host: smtpHost || undefined, smtp_port: smtpPort, is_default: isDefault });
      onOpenChange(false);
    } finally { setSubmitting(false); }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md p-6">
        <form onSubmit={handleSubmit} className="space-y-4">
          <DialogHeader className="pr-6"><DialogTitle>{account ? 'Edit Email Account' : 'Add Email Account'}</DialogTitle></DialogHeader>
          <ProviderFields provider={provider} setProvider={setProvider} smtpHost={smtpHost} setSmtpHost={setSmtpHost} smtpPort={smtpPort} setSmtpPort={setSmtpPort} />
          <div className="space-y-1"><Label className="text-xs">Email Address</Label><Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@outlook.com" className="h-8 text-xs" /></div>
          <div className="space-y-1"><Label className="text-xs">Receipt / Sender Name</Label><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="Full Name, Company or Sender Name" className="h-8 text-xs" /></div>
          <div className="space-y-1"><Label className="text-xs">Password / App Password</Label><Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder={account?.has_password ? '(unchanged)' : 'Enter password'} className="h-8 text-xs" /></div>
          <DialogFooter className="pt-2"><Button type="button" variant="outline" size="sm" onClick={() => onOpenChange(false)}>Cancel</Button><Button type="submit" size="sm" disabled={submitting}>{submitting ? 'Saving...' : 'Save Account'}</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
