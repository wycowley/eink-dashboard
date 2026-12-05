/** Mirrors backend/app/models/connection.py. */
export type ConnectionType = 'none' | 'api_key' | 'secret_url' | 'oauth' | 'mcp';
export type ConnectionStatus = 'connected' | 'expiring' | 'needs_reauth' | 'error';

export interface ConnectionCreate {
  type: ConnectionType;
  provider: string;
  display_name: string;
  scopes?: string[];
  /** Hosts code tools may send this connection's secrets to. */
  allowed_hosts?: string[];
}

export interface Connection extends Required<ConnectionCreate> {
  id: string;
  status: ConnectionStatus;
  last_ok_at: string | null;
  last_error: string | null;
  expires_at: string | null;
  secret_names: string[];
  created_at: string;
  updated_at: string;
}

export type SignInStatus =
  'none' | 'signing_in' | 'connected' | 'declined' | 'timed_out' | 'failed';

/** A reconnect of an OAuth or MCP connection. `url` is the provider's page to open. */
export interface SignIn {
  status: SignInStatus;
  url: string | null;
  error: string | null;
}

/**
 * Secret names a connection can give its tools. OAuth connections store one `oauth_tokens`
 * secret and hand tools a fresh `access_token` from it.
 */
export function providedSecrets(connection: Connection): string[] {
  const { type, secret_names } = connection;
  return type === 'oauth' && secret_names.includes('oauth_tokens')
    ? [...secret_names, 'access_token']
    : secret_names;
}
