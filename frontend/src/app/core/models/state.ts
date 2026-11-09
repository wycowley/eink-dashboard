/** Mirrors backend/app/models/state.py. */
export interface StateEntry {
  key: string;
  value: unknown;
  source: string | null;
  /** The producer is failing; the value is last-good. */
  stale: boolean;
  updated_at: string;
}
