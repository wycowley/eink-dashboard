/** Mirrors backend/app/models/state.py. */
export interface StateEntry {
  key: string;
  value: unknown;
  source: string | null;
  /** The producer is failing; the value is last-good. */
  stale: boolean;
  updated_at: string;
}

/**
 * True when the state value at `key` (then `path`) compares to `value` with `op`. `within` and
 * `older_than` read it as a time and take a duration like "5m".
 */
export interface StateCondition {
  key: string;
  /** Dot-separated, into the value: "messages.0.date". */
  path?: string | null;
  op: 'exists' | 'eq' | 'ne' | 'gt' | 'lt' | 'truthy' | 'within' | 'older_than';
  value?: unknown;
}
