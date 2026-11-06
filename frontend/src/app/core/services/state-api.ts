import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { StateEntry } from '../models';

@Injectable({ providedIn: 'root' })
export class StateApi {
  private readonly api = inject(ApiClient);

  list(prefix?: string) {
    return this.api.get<StateEntry[]>('/state', { prefix });
  }

  get(key: string) {
    return this.api.get<StateEntry>(`/state/${encodeURIComponent(key)}`);
  }

  set(key: string, value: unknown) {
    return this.api.put<StateEntry>(`/state/${encodeURIComponent(key)}`, { value });
  }

  delete(key: string) {
    return this.api.delete(`/state/${encodeURIComponent(key)}`);
  }
}
