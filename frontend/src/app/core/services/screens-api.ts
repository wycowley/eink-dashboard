import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';

@Injectable({ providedIn: 'root' })
export class ScreensApi {
  private readonly api = inject(ApiClient);

  /** The panel image as the display shows it. */
  image(screenId: string) {
    return this.api.blob(`/render/${encodeURIComponent(screenId)}.png`);
  }
}
