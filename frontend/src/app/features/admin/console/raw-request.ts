import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../../../core/api/api-client';

/**
 * The console's way to call the API. Unlike core/services it is untyped and
 * returns error responses as data, which only a debugging tool wants. Kept in
 * this feature so nothing else uses it.
 */
@Injectable({ providedIn: 'root' })
export class RawRequest {
  private readonly api = inject(ApiClient);

  send(method: string, path: string, body?: unknown) {
    return this.api.raw(method, path, body);
  }
}
