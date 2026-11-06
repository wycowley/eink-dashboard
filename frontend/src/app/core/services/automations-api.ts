import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { Automation, AutomationCreate } from '../models';

@Injectable({ providedIn: 'root' })
export class AutomationsApi {
  private readonly api = inject(ApiClient);

  list(enabledOnly = false) {
    return this.api.get<Automation[]>('/automations', { enabled_only: enabledOnly || undefined });
  }

  get(id: string) {
    return this.api.get<Automation>(`/automations/${id}`);
  }

  create(data: AutomationCreate) {
    return this.api.post<Automation>('/automations', data);
  }

  update(id: string, data: AutomationCreate) {
    return this.api.put<Automation>(`/automations/${id}`, data);
  }

  delete(id: string) {
    return this.api.delete(`/automations/${id}`);
  }

  /** Run now, ignoring schedule. A failed run still succeeds here: check `last_run_status`. */
  run(id: string) {
    return this.api.post<Automation>(`/automations/${id}/run`);
  }
}
