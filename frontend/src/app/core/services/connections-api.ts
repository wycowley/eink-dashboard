import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { Connection, ConnectionCreate, SignIn } from '../models';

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

  deleteSecret(id: string, name: string) {
    return this.api.delete(`/connections/${id}/secrets/${encodeURIComponent(name)}`);
  }

  setSecret(id: string, name: string, value: string) {
    return this.api.put<Connection>(`/connections/${id}/secrets/${encodeURIComponent(name)}`, {
      value,
    });
  }

  startSignIn(id: string, origin: string) {
    return this.api.post<SignIn>(`/connections/${id}/sign-in`, { origin });
  }

  getSignIn(id: string) {
    return this.api.get<SignIn>(`/connections/${id}/sign-in`);
  }
}
