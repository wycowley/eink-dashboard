import { SecretRequest } from './connection';

/** Mirrors backend/app/models/thread.py and the events of POST /threads/{id}/turns. */
export interface Thread {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface Turn {
  id: string;
  status: 'running' | 'completed' | 'failed' | 'cancelled';
  error: string | null;
  /** Its changes not yet undone. */
  changes: number;
}

export interface ThreadItem {
  id: number;
  turn_id: string;
  /** A Responses API item, as sent to or received from the model. */
  item: Record<string, unknown>;
}

export interface ThreadDetail extends Thread {
  turns: Turn[];
  items: ThreadItem[];
  /** A running turn waiting for the user to enter a secret. */
  secret_request: SecretRequest | null;
}

export type SecretResult = 'saved' | 'approved' | 'cancelled' | 'timed_out';

export interface AgentChange {
  id: number;
  turn_id: string;
  entity: string;
  entity_id: string;
}

export type AgentEvent =
  | { type: 'turn_started'; turn_id: string }
  | { type: 'text'; delta: string }
  | { type: 'tool_call'; call_id: string; name: string; arguments: string }
  | { type: 'tool_result'; call_id: string; ok: boolean; output: string }
  | { type: 'secret_request'; request: SecretRequest }
  | { type: 'secret_request_closed'; id: string; result: SecretResult }
  | {
      type: 'turn_finished';
      turn_id: string;
      status: 'completed' | 'failed' | 'cancelled';
      error: string | null;
      changes: AgentChange[];
    };

export interface UndoResult {
  undone: AgentChange[];
  skipped: unknown[];
}
