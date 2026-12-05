/** Mirrors backend/app/models/run.py. */
export type RunTrigger = 'schedule' | 'on_change' | 'manual';

export interface AutomationRun {
  id: string;
  automation_id: string;
  /** As it was named when it ran. */
  automation_name: string;
  triggered_by: RunTrigger;
  started_at: string;
  duration_ms: number;
  status: 'ok' | 'error' | 'timeout';
  /** The output differed from the stored value. */
  changed: boolean;
  error: string | null;
  tokens: number;
  cost_usd: number | null;
}
