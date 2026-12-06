import { RequestResult, UserRequest } from './user-request';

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
  /** A running turn waiting for the user to answer a card. */
  pending_request: UserRequest | null;
  /** Size of the latest model call's context. */
  context_tokens: number;
  suggest_new_thread: boolean;
  /** The size at which a new thread is suggested. */
  context_nudge_tokens: number;
}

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
  /** `arguments` is set when they were only known once the call finished (hosted tools). */
  | { type: 'tool_result'; call_id: string; ok: boolean; output: string; arguments?: string }
  | { type: 'context'; tokens: number }
  | { type: 'user_request'; request: UserRequest }
  | { type: 'user_request_closed'; id: string; result: RequestResult }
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
