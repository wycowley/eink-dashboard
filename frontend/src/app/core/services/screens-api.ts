import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { Screen, ScreenOrder } from '../models';

@Injectable({ providedIn: 'root' })
export class ScreensApi {
  private readonly api = inject(ApiClient);

  /** All screens: enabled first, each group highest priority first. */
  list() {
    return this.api.get<Screen[]>('/screens');
  }

  /** Sets priority and enabled from list position. Returns all screens. */
  arrange(order: ScreenOrder) {
    return this.api.put<Screen[]>('/screens/order', order);
  }

  delete(screenId: string) {
    return this.api.delete(`/screens/${encodeURIComponent(screenId)}`);
  }

  /** The rendered screen as an 800x480 HTML page. */
  pageUrl(screenId: string): string {
    return `/render/${encodeURIComponent(screenId)}`;
  }
}
