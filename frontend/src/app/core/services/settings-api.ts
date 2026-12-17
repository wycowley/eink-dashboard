import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { QuietHours, QuietHoursStatus, TimezoneSetting, TimezoneStatus } from '../models';

@Injectable({ providedIn: 'root' })
export class SettingsApi {
  private readonly api = inject(ApiClient);

  quietHours() {
    return this.api.get<QuietHoursStatus>('/settings/quiet-hours');
  }

  setQuietHours(value: QuietHours) {
    return this.api.put<QuietHoursStatus>('/settings/quiet-hours', value);
  }

  timezone() {
    return this.api.get<TimezoneStatus>('/settings/timezone');
  }

  setTimezone(value: TimezoneSetting) {
    return this.api.put<TimezoneStatus>('/settings/timezone', value);
  }
}
