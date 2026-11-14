/** Mirrors backend/app/models/display.py. */
export interface DisplayScreen {
  id: string;
  name: string;
}

export interface DisplayStatus {
  screen_id: string | null;
  reason: 'pinned' | 'triggered' | 'home' | 'none';
  pinned_until: string | null;
  /** Enabled screens in knob order. */
  screens: DisplayScreen[];
}
