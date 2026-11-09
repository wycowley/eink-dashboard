import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../../../core/api/api-client';

/** Untyped API calls that return errors as data. Admin console only. */
@Injectable({ providedIn: 'root' })
export class RawRequest {
  private readonly api = inject(ApiClient);

  send(method: string, path: string, body?: unknown) {
    return this.api.raw(method, path, body);
  }
}
