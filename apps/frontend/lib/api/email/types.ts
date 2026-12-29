export type EmailProviderType = 'smtp' | 'outlook' | 'gmail';

export interface EmailAccount {
  account_id: string;
  provider: EmailProviderType;
  email: string;
  display_name: string;
  is_default: boolean;
  smtp_host?: string | null;
  smtp_port: number;
  use_tls: boolean;
  has_password: boolean;
  has_oauth: boolean;
  email_signature?: string | null;
  created_at: string;
  updated_at: string;
}

export interface EmailAccountCreatePayload {
  provider: EmailProviderType;
  email: string;
  display_name?: string;
  is_default?: boolean;
  smtp_host?: string;
  smtp_port?: number;
  use_tls?: boolean;
  password?: string;
  email_signature?: string;
}

export interface EmailAccountUpdatePayload {
  display_name?: string;
  is_default?: boolean;
  smtp_host?: string;
  smtp_port?: number;
  use_tls?: boolean;
  password?: string;
  email_signature?: string;
}

export interface EmailAccountTestResponse {
  status: string;
  message?: string;
}
