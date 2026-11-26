import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { Widget } from '../models';

@Injectable({ providedIn: 'root' })
export class WidgetsApi {
  private readonly api = inject(ApiClient);

  list() {
    return this.api.get<Widget[]>('/widgets');
  }

  /** 409 while a screen places it. */
  delete(widgetId: string) {
    return this.api.delete(`/widgets/${encodeURIComponent(widgetId)}`);
  }

  /** The widget alone with current state, as a `w`x`h` HTML page. */
  pageUrl(widgetId: string, w: number, h: number): string {
    return `/render/widgets/${encodeURIComponent(widgetId)}?w=${w}&h=${h}`;
  }
}
