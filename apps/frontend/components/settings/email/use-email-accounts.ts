import { useCallback, useEffect, useState } from 'react';
import {
  createEmailAccount,
  deleteEmailAccount,
  fetchEmailAccounts,
  setDefaultEmailAccount,
  testEmailAccount,
  updateEmailAccount,
} from '@/lib/api/email/accounts';
import type {
  EmailAccount,
  EmailAccountCreatePayload,
  EmailAccountUpdatePayload,
} from '@/lib/api/email/types';

export function useEmailAccounts() {
  const [accounts, setAccounts] = useState<EmailAccount[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadAccounts = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await fetchEmailAccounts();
      setAccounts(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load accounts');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAccounts();
  }, [loadAccounts]);

  const addAccount = async (payload: EmailAccountCreatePayload) => {
    const created = await createEmailAccount(payload);
    setAccounts((prev) =>
      payload.is_default
        ? [...prev.map((a) => ({ ...a, is_default: false })), created]
        : [...prev, created]
    );
    return created;
  };

  const editAccount = async (id: string, payload: EmailAccountUpdatePayload) => {
    const updated = await updateEmailAccount(id, payload);
    setAccounts((prev) =>
      prev.map((a) => (a.account_id === id ? updated : payload.is_default ? { ...a, is_default: false } : a))
    );
    return updated;
  };

  const removeAccount = async (id: string) => {
    await deleteEmailAccount(id);
    setAccounts((prev) => prev.filter((a) => a.account_id !== id));
  };

  const makeDefault = async (id: string) => {
    await setDefaultEmailAccount(id);
    setAccounts((prev) =>
      prev.map((a) => ({ ...a, is_default: a.account_id === id }))
    );
  };

  const testConnection = async (id: string) => {
    return await testEmailAccount(id);
  };

  return {
    accounts,
    isLoading,
    error,
    refresh: loadAccounts,
    addAccount,
    editAccount,
    removeAccount,
    makeDefault,
    testConnection,
  };
}
