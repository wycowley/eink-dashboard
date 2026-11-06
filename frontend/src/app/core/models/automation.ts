/** Mirrors backend/app/models/automation.py. */
export type Schedule = { kind: 'interval'; every_seconds: number } | { kind: 'manual' };

export interface AutomationStep {
  tool: string;
  inputs: Record<string, unknown>;
  /** Dashboard state key the step's output is written to. */
  output_key: string | null;
}

export type AutomationStatus = 'active' | 'blocked';
export type RunStatus = 'ok' | 'error' | 'timeout';

/** The user-editable fields: the body for create and update. */
export interface AutomationCreate {
  name: string;
  description?: string;
  schedule: Schedule;
  steps: AutomationStep[];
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
