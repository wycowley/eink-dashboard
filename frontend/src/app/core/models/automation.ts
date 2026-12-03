/** Mirrors backend/app/models/automation.py. */
export type Schedule =
  | { kind: 'interval'; every_seconds: number }
  | { kind: 'cron'; expression: string }
  | { kind: 'manual' }
  | { kind: 'on_change'; keys: string[] };

export interface StateRef {
  $state: string;
}

export type AutomationStatus = 'active' | 'blocked' | 'needs_approval';
export type RunStatus = 'ok' | 'error' | 'timeout';

export interface AutomationCreate {
  name: string;
  description?: string;
  schedule: Schedule;
  tool: string;
  inputs?: Record<string, unknown>;
  output_key: string;
  enabled?: boolean;
}

export interface Automation extends Required<AutomationCreate> {
  id: string;
  status: AutomationStatus;
  last_run_at: string | null;
  last_run_status: RunStatus | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}
