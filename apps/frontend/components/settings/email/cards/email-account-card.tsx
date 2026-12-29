'use client';

import React from 'react';
import { Star, Trash2, Edit3, CheckCircle2, Loader2, Send } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { ProviderBadge } from './provider-badge';
import type { EmailAccount } from '@/lib/api/email/types';

interface EmailAccountCardProps {
  account: EmailAccount;
  onSetDefault: (id: string) => void;
  onEdit: (account: EmailAccount) => void;
  onDelete: (id: string) => void;
  onTest: (id: string) => void;
  isTesting?: boolean;
}

export function EmailAccountCard({
  account,
  onSetDefault,
  onEdit,
  onDelete,
  onTest,
  isTesting,
}: EmailAccountCardProps) {
  return (
    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-input bg-card p-4 shadow-sm">
      <div className="flex flex-col gap-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-semibold text-sm truncate">{account.email}</span>
          <ProviderBadge provider={account.provider} />
          {account.is_default && (
            <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 dark:bg-amber-950/40 text-amber-800 dark:text-amber-300 border border-amber-300 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider">
              <Star className="w-2.5 h-2.5 fill-current" /> Default
            </span>
          )}
        </div>
        {account.display_name && (
          <span className="text-xs text-muted-foreground">{account.display_name}</span>
        )}
      </div>

      <div className="flex items-center gap-1.5 shrink-0">
        {!account.is_default && (
          <Button variant="ghost" size="sm" onClick={() => onSetDefault(account.account_id)} className="h-8 text-xs text-muted-foreground">
            <Star className="w-3.5 h-3.5 mr-1" /> Default
          </Button>
        )}
        <Button variant="outline" size="sm" onClick={() => onTest(account.account_id)} disabled={isTesting} className="h-8 text-xs">
          {isTesting ? <Loader2 className="w-3 h-3 animate-spin mr-1" /> : <Send className="w-3 h-3 mr-1" />} Test
        </Button>
        <Button variant="ghost" size="sm" onClick={() => onEdit(account)} className="h-8 px-2 text-muted-foreground"><Edit3 className="w-3.5 h-3.5" /></Button>
        <Button variant="ghost" size="sm" onClick={() => onDelete(account.account_id)} className="h-8 px-2 text-destructive hover:bg-destructive/10"><Trash2 className="w-3.5 h-3.5" /></Button>
      </div>
    </div>
  );
}
