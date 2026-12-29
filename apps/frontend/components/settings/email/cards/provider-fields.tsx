'use client';

import React from 'react';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import type { EmailProviderType } from '@/lib/api/email/types';

interface ProviderFieldsProps {
  provider: EmailProviderType;
  setProvider: (p: EmailProviderType) => void;
  smtpHost: string;
  setSmtpHost: (h: string) => void;
  smtpPort: number;
  setSmtpPort: (p: number) => void;
}

export function ProviderFields({
  provider,
  setProvider,
  smtpHost,
  setSmtpHost,
  smtpPort,
  setSmtpPort,
}: ProviderFieldsProps) {
  return (
    <div className="space-y-3">
      <div className="space-y-1.5">
        <Label className="text-xs">SMTP Type / Provider</Label>
        <select
          value={provider}
          onChange={(e) => setProvider(e.target.value as EmailProviderType)}
          className="h-9 w-full rounded-md border border-input bg-background px-3 text-xs"
        >
          <option value="outlook">Microsoft Outlook / Office 365</option>
          <option value="gmail">Gmail</option>
          <option value="smtp">Custom SMTP Server</option>
        </select>
      </div>

      {provider === 'outlook' && (
        <p className="text-[11px] text-muted-foreground bg-muted/40 p-2.5 rounded-lg border">
          Uses <strong>smtp-mail.outlook.com:587</strong> with STARTTLS. Use an App Password if 2FA is active.
        </p>
      )}

      {provider === 'smtp' && (
        <div className="grid grid-cols-3 gap-2">
          <div className="col-span-2 space-y-1">
            <Label className="text-xs">SMTP Host</Label>
            <Input value={smtpHost} onChange={(e) => setSmtpHost(e.target.value)} placeholder="mail.domain.com" className="h-8 text-xs" />
          </div>
          <div className="space-y-1">
            <Label className="text-xs">Port</Label>
            <Input type="number" value={smtpPort} onChange={(e) => setSmtpPort(Number(e.target.value))} className="h-8 text-xs" />
          </div>
        </div>
      )}
    </div>
  );
}
