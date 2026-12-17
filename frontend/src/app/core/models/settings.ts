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

export interface TimezoneSetting {
  /** IANA name like "America/Denver"; null uses the Pi's system timezone. */
  timezone: string | null;
}

export interface TimezoneStatus extends TimezoneSetting {
  /** The timezone in effect, when its name is known. */
  effective: string | null;
  /** The Pi's local time now, ISO 8601 with offset. */
  now: string;
}
