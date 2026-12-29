import type { GitHubStatusResponse } from '@/lib/api/mcp';

export interface GitHubSettingsState {
  status: GitHubStatusResponse | null;
  loading: boolean;
  connecting: boolean;
  disconnecting: boolean;
  savingConfig: boolean;
  error: string | null;
  success: string | null;
  patToken: string;
  clientId: string;
  clientSecret: string;
  hasClientSecret: boolean;
  callbackUrl: string;
}

export interface GitHubSettingsActions {
  setPatToken: (v: string) => void;
  setClientId: (v: string) => void;
  setClientSecret: (v: string) => void;
  connectWithOAuth: () => Promise<void>;
  connectWithPat: () => Promise<void>;
  disconnect: () => Promise<void>;
  saveOAuthConfig: () => Promise<void>;
  copyCallbackUrl: () => Promise<void>;
}

export type GitHubSettingsHook = GitHubSettingsState & GitHubSettingsActions;
