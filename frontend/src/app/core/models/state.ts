/** Mirrors backend/app/models/state.py. */
export interface StateEntry {
  key: string;
  value: unknown;
  source: string | null;
  /** The producer is failing; the value is last-good. */
  stale: boolean;
  updated_at: string;
}

/** True when the state value at `key` compares to `value` with `op`. */
export interface StateCondition {
  key: string;
  op: 'exists' | 'eq' | 'ne' | 'gt' | 'lt' | 'truthy';
  value?: unknown;
}
