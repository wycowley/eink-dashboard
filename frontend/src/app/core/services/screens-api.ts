import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import {
  Placement,
  PlacementCreate,
  PlacementUpdate,
  Screen,
  ScreenCreate,
  ScreenOrder,
  ScreenUpdate,
} from '../models';

@Injectable({ providedIn: 'root' })
export class ScreensApi {
  private readonly api = inject(ApiClient);

  /** All screens: enabled first, each group highest priority first. */
  list() {
    return this.api.get<Screen[]>('/screens');
  }

  get(screenId: string) {
    return this.api.get<Screen>(`/screens/${encodeURIComponent(screenId)}`);
  }

  create(data: ScreenCreate) {
    return this.api.post<Screen>('/screens', data);
  }

  update(screenId: string, changes: ScreenUpdate) {
    return this.api.patch<Screen>(`/screens/${encodeURIComponent(screenId)}`, changes);
  }

  /** Sets priority and enabled from list position. Returns all screens. */
  arrange(order: ScreenOrder) {
    return this.api.put<Screen[]>('/screens/order', order);
  }

  delete(screenId: string) {
    return this.api.delete(`/screens/${encodeURIComponent(screenId)}`);
  }

  addPlacement(screenId: string, data: PlacementCreate) {
    return this.api.post<Placement>(`/screens/${encodeURIComponent(screenId)}/placements`, data);
  }

  /** 422 if the result leaves the panel. */
  updatePlacement(screenId: string, placementId: string, changes: PlacementUpdate) {
    return this.api.patch<Placement>(
      `/screens/${encodeURIComponent(screenId)}/placements/${encodeURIComponent(placementId)}`,
      changes,
    );
  }

  removePlacement(screenId: string, placementId: string) {
    return this.api.delete(
      `/screens/${encodeURIComponent(screenId)}/placements/${encodeURIComponent(placementId)}`,
    );
  }

  /** The rendered screen as an 800x480 HTML page. */
  pageUrl(screenId: string): string {
    return `/render/${encodeURIComponent(screenId)}`;
  }
}
