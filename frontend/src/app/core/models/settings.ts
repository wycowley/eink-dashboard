/** Mirrors backend/app/models/settings.py. Times are "HH:MM", local to the Pi. */
export interface QuietHours {
  enabled: boolean;
  start: string;
  end: string;
}

export interface QuietHoursStatus extends QuietHours {
  /** The window covers the Pi's local time now. */
  active: boolean;
}
