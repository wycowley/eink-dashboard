import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { QuietHours, QuietHoursStatus } from '../models';

@Injectable({ providedIn: 'root' })
export class SettingsApi {
  private readonly api = inject(ApiClient);

  quietHours() {
    return this.api.get<QuietHoursStatus>('/settings/quiet-hours');
  }

  setQuietHours(value: QuietHours) {
    return this.api.put<QuietHoursStatus>('/settings/quiet-hours', value);
  }
}
