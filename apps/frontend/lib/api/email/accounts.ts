import { apiDelete, apiFetch, apiPost, apiPut } from '../client';
import type {
  EmailAccount,
  EmailAccountCreatePayload,
  EmailAccountTestResponse,
  EmailAccountUpdatePayload,
} from './types';

function extractDetail(data: unknown): string | null {
  if (data && typeof data === 'object' && 'detail' in data) {
    const detail = (data as { detail: unknown }).detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') {
      return detail[0].msg;
    }
  }
  return null;
}

async function asJson<T>(res: Response, fallback: string): Promise<T> {
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(extractDetail(data) || `${fallback} (status ${res.status}).`);
  }
  return res.json() as Promise<T>;
}

export async function fetchEmailAccounts(): Promise<EmailAccount[]> {
  const res = await apiFetch('/email/accounts', { credentials: 'include' });
  return asJson<EmailAccount[]>(res, 'Failed to fetch email accounts');
}

export async function createEmailAccount(
  payload: EmailAccountCreatePayload
): Promise<EmailAccount> {
  const res = await apiPost('/email/accounts', payload);
  return asJson<EmailAccount>(res, 'Failed to create email account');
}

export async function updateEmailAccount(
  accountId: string,
  payload: EmailAccountUpdatePayload
): Promise<EmailAccount> {
  const res = await apiPut(`/email/accounts/${encodeURIComponent(accountId)}`, payload);
  return asJson<EmailAccount>(res, 'Failed to update email account');
}

export async function deleteEmailAccount(accountId: string): Promise<void> {
  const res = await apiDelete(`/email/accounts/${encodeURIComponent(accountId)}`);
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(extractDetail(data) || `Failed to delete account (status ${res.status}).`);
  }
}

export async function setDefaultEmailAccount(accountId: string): Promise<EmailAccount> {
  const res = await apiPost(`/email/accounts/${encodeURIComponent(accountId)}/default`, {});
  return asJson<EmailAccount>(res, 'Failed to set default account');
}

export async function testEmailAccount(accountId: string): Promise<EmailAccountTestResponse> {
  const res = await apiPost(`/email/accounts/${encodeURIComponent(accountId)}/test`, {});
  return asJson<EmailAccountTestResponse>(res, 'Failed to test account connection');
}
