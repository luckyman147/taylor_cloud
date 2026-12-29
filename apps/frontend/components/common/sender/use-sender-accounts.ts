import { useCallback, useEffect, useState } from 'react';
import { fetchEmailAccounts } from '@/lib/api/email/accounts';
import { fetchEmailConfig } from '@/lib/api/email';
import type { EmailAccount } from '@/lib/api/email/types';

export function useSenderAccounts() {
  const [accounts, setAccounts] = useState<EmailAccount[]>([]);
  const [selectedAccountId, setSelectedAccountId] = useState<string | null>(null);
  const [isConfigured, setIsConfigured] = useState(false);
  const [senderName, setSenderName] = useState('');
  const [isLoading, setIsLoading] = useState(true);

  const load = useCallback(async () => {
    setIsLoading(true);
    try {
      const data = await fetchEmailAccounts();
      setAccounts(data);
      if (data.length > 0) {
        const defaultAcc = data.find((a) => a.is_default) || data[0];
        setSelectedAccountId(defaultAcc.account_id);
        setIsConfigured(true);
        setSenderName(defaultAcc.display_name || '');
        return;
      }
      const legacy = await fetchEmailConfig();
      const legacyOk = Boolean(legacy.smtp_host && legacy.sender_email && legacy.has_password);
      setIsConfigured(legacyOk);
      setSenderName(legacy.sender_name || '');
    } catch {
      setIsConfigured(false);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const selectedAccount = accounts.find((a) => a.account_id === selectedAccountId) || null;

  return {
    accounts,
    selectedAccountId,
    selectedAccount,
    setSelectedAccountId,
    isConfigured,
    senderName,
    isLoading,
    refresh: load,
  };
}
