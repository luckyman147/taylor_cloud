/**
 * LinkedIn session API — per-user cookies for the linkedin-mcp supervisor.
 *
 * Cookie values are write-only: the backend returns only presence +
 * freshness, never the stored values.
 */

import { apiFetch, apiPut, apiDelete } from './client';

export interface LinkedInSessionStatus {
  configured: boolean;
  updated_at: string | null;
}

export interface LinkedInSessionUpsert {
  li_at: string;
  jsessionid?: string;
}

async function readJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // keep statusText
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

/** GET /linkedin/session — is a LinkedIn session stored for this user? */
export async function fetchLinkedInSession(): Promise<LinkedInSessionStatus> {
  const res = await apiFetch('/linkedin/session');
  return readJson<LinkedInSessionStatus>(res);
}

/** PUT /linkedin/session — save (replace) the user's LinkedIn cookies. */
export async function saveLinkedInSession(
  payload: LinkedInSessionUpsert
): Promise<LinkedInSessionStatus> {
  const res = await apiPut('/linkedin/session', payload);
  return readJson<LinkedInSessionStatus>(res);
}

/** DELETE /linkedin/session — unlink the stored session. */
export async function deleteLinkedInSession(): Promise<{ removed: boolean }> {
  const res = await apiDelete('/linkedin/session');
  return readJson<{ removed: boolean }>(res);
}
