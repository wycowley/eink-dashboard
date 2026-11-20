/** Mirrors backend/app/models/connection.py. */
export type ConnectionType = 'none' | 'api_key' | 'secret_url' | 'oauth' | 'mcp';
export type ConnectionStatus = 'connected' | 'expiring' | 'needs_reauth' | 'error';

export interface ConnectionCreate {
  type: ConnectionType;
  provider: string;
  display_name: string;
  scopes?: string[];
  /** Hosts http tools may send this connection's secrets to. */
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
