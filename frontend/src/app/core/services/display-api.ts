import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { DisplayStatus } from '../models';

@Injectable({ providedIn: 'root' })
export class DisplayApi {
  private readonly api = inject(ApiClient);

  status() {
    return this.api.get<DisplayStatus>('/display');
  }

  /** Shows the screen for 15 minutes. */
  pin(screenId: string) {
    return this.api.put<DisplayStatus>('/display/pin', { screen_id: screenId });
  }
}
