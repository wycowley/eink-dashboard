/** Mirrors backend/app/models/screen.py and placement.py. */
import { StateCondition } from './state';

export interface Placement {
  id: string;
  widget_id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  /** Hidden unless this holds. */
  when: StateCondition | null;
  /** Higher draws on top. */
  z: number;
}

export interface ScreenRules {
  /** While true, the screen takes over the display. */
  when: StateCondition | null;
}

export interface Screen {
  id: string;
  name: string;
  description: string;
  rules: ScreenRules;
  /** Higher comes first: the knob order, and the top one is home. */
  priority: number;
  enabled: boolean;
  placements: Placement[];
  created_at: string;
  updated_at: string;
}

/** Ids top to bottom; enabled ones in knob order. */
export interface ScreenOrder {
  enabled: string[];
  disabled: string[];
}
