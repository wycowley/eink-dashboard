import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { Health } from '../models';

@Injectable({ providedIn: 'root' })
export class HealthApi {
  private readonly api = inject(ApiClient);

  get() {
    return this.api.get<Health>('/health');
  }
}
