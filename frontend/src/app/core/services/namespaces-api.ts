import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { Namespace } from '../models';

@Injectable({ providedIn: 'root' })
export class NamespacesApi {
  private readonly api = inject(ApiClient);

  list() {
    return this.api.get<Namespace[]>('/namespaces');
  }
}
