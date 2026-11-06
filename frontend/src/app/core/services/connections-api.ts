import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { Connection, ConnectionCreate } from '../models';

@Injectable({ providedIn: 'root' })
export class ConnectionsApi {
  private readonly api = inject(ApiClient);

  list() {
    return this.api.get<Connection[]>('/connections');
  }

  get(id: string) {
    return this.api.get<Connection>(`/connections/${id}`);
  }

  create(data: ConnectionCreate) {
    return this.api.post<Connection>('/connections', data);
  }

  delete(id: string) {
    return this.api.delete(`/connections/${id}`);
  }

  /** Secrets are write-only: the response lists names, never values. */
  setSecret(id: string, name: string, value: string) {
    return this.api.put<Connection>(`/connections/${id}/secrets/${encodeURIComponent(name)}`, {
      value,
    });
  }
}
