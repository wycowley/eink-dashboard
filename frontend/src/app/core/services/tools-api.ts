import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { Tool } from '../models';

@Injectable({ providedIn: 'root' })
export class ToolsApi {
  private readonly api = inject(ApiClient);

  list(namespaceId?: string) {
    return this.api.get<Tool[]>('/tools', { namespace_id: namespaceId });
  }

  get(id: string) {
    return this.api.get<Tool>(`/tools/${id}`);
  }

  test(id: string, inputs: Record<string, unknown>) {
    return this.api.post<Record<string, unknown>>(`/tools/${id}/test`, { inputs });
  }

  delete(id: string) {
    return this.api.delete(`/tools/${id}`);
  }

  setConnection(id: string, connectionId: string | null) {
    return this.api.put<Tool>(`/tools/${id}/connection`, { connection_id: connectionId });
  }
}
