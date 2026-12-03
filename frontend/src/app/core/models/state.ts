/** Mirrors backend/app/models/state.py. */
export interface StateEntry {
  key: string;
  value: unknown;
  source: string | null;
  /** The producer is failing; the value is last-good. */
  stale: boolean;
  updated_at: string;
}

export type StateConditionOp =
  | 'exists'
  | 'truthy'
  | 'eq'
  | 'ne'
  | 'gt'
  | 'gte'
  | 'lt'
  | 'lte'
  | 'in'
  | 'within'
  | 'older_than';

export interface LeafCondition {
  key: string;
  /** Dot-separated, into the value: "messages.0.date". */
  path?: string | null;
  op: StateConditionOp;
  value?: unknown;
}

export interface TimeBetweenCondition {
  op: 'time_between';
  value: [string, string];
}

/**
 * A state check, a `time_between` window, or a compound (`all` / `any` / `not`) condition.
 */
export type StateCondition =
  | LeafCondition
  | TimeBetweenCondition
  | { all: StateCondition[] }
  | { any: StateCondition[] }
  | { not: StateCondition };
