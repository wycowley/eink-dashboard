/** Mirrors backend/app/models/state.py. */
export interface StateEntry {
  key: string;
  value: unknown;
  /** What wrote it, e.g. "automation:<id>" or "user". */
  source: string | null;
  /** Set when the producer is failing; the value is the last good one. */
  stale: boolean;
  updated_at: string;
}
