import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { UsageSummary } from '../models';

@Injectable({ providedIn: 'root' })
export class UsageApi {
  private readonly api = inject(ApiClient);

  /** Token usage and cost over the last `days`. */
  summary(days: number) {
    return this.api.get<UsageSummary>('/usage', { days });
  }
}
