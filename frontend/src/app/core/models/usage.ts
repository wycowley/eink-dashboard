/** Mirrors backend/app/models/usage.py. */
export interface UsageTotals {
  calls: number;
  input_tokens: number;
  /** Part of input_tokens. */
  cached_input_tokens: number;
  output_tokens: number;
  /** Part of output_tokens. */
  reasoning_tokens: number;
  /** Null when none of the calls had a price. */
  cost_usd: number | null;
  /** Calls to a model with no configured price, left out of cost_usd. */
  unpriced_calls: number;
}

export type UsageSource = 'agent' | 'automation' | 'other';

export interface DayUsage extends UsageTotals {
  /** YYYY-MM-DD, UTC. */
  day: string;
  source: UsageSource;
}

export interface AutomationUsage extends UsageTotals {
  automation_id: string;
  /** Null if the automation has been deleted. */
  automation_name: string | null;
}

export interface UsageSummary {
  days: number;
  totals: UsageTotals;
  by_day: DayUsage[];
  by_automation: AutomationUsage[];
}
