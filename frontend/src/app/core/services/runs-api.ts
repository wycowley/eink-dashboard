import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { AutomationRun } from '../models';

@Injectable({ providedIn: 'root' })
export class RunsApi {
  private readonly api = inject(ApiClient);

  /** Newest first; page back with `before` = the last run's `started_at`. */
  list(options: { limit?: number; before?: string; errorsOnly?: boolean } = {}) {
    return this.api.get<AutomationRun[]>('/runs', {
      limit: options.limit,
      before: options.before,
      errors_only: options.errorsOnly || undefined,
    });
  }
}
