'use client';

import React, { useState } from 'react';
import { Plus, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useToast } from '@/components/ui/toast';
import { useEmailAccounts } from './use-email-accounts';
import { EmailAccountCard } from './cards/email-account-card';
import { EmailAccountDialog } from './email-account-dialog';
import type { EmailAccount, EmailAccountCreatePayload } from '@/lib/api/email/types';

export function EmailAccountsSection() {
  const { accounts, isLoading, addAccount, editAccount, removeAccount, makeDefault, testConnection } = useEmailAccounts();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingAccount, setEditingAccount] = useState<EmailAccount | null>(null);
  const [testingId, setTestingId] = useState<string | null>(null);
  const { showToast } = useToast();

  const handleSave = async (payload: EmailAccountCreatePayload) => {
    try {
      if (editingAccount) { await editAccount(editingAccount.account_id, payload); showToast('Account updated', 'success'); }
      else { await addAccount(payload); showToast('Account connected', 'success'); }
    } catch (e) { showToast(e instanceof Error ? e.message : 'Failed to save', 'error'); }
  };

  const handleTest = async (id: string) => {
    setTestingId(id);
    try { await testConnection(id); showToast('Connection successful!', 'success'); }
    catch (e) { showToast(e instanceof Error ? e.message : 'Connection test failed', 'error'); }
    finally { setTestingId(null); }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div><h3 className="text-sm font-semibold text-foreground">Sender Email Accounts</h3><p className="text-xs text-muted-foreground">Configure Microsoft Outlook, Gmail, or SMTP sender accounts</p></div>
        <Button size="sm" onClick={() => { setEditingAccount(null); setDialogOpen(true); }} className="h-8 gap-1 text-xs"><Plus className="w-3.5 h-3.5" /> Add Account</Button>
      </div>
      {isLoading ? <div className="p-4 text-center"><Loader2 className="w-5 h-5 animate-spin mx-auto text-muted-foreground" /></div> : (
        <div className="space-y-2">
          {accounts.map((acc) => (
            <EmailAccountCard key={acc.account_id} account={acc} onSetDefault={makeDefault} onEdit={(a) => { setEditingAccount(a); setDialogOpen(true); }} onDelete={removeAccount} onTest={handleTest} isTesting={testingId === acc.account_id} />
          ))}
          {accounts.length === 0 && <p className="text-xs text-muted-foreground border border-dashed rounded-xl p-4 text-center">No sender accounts configured yet. Add Microsoft Outlook or Gmail above.</p>}
        </div>
      )}
      <EmailAccountDialog open={dialogOpen} onOpenChange={setDialogOpen} account={editingAccount} onSave={handleSave} />
    </div>
  );
}
