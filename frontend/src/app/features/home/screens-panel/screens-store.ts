import { Injectable, effect, inject, signal } from '@angular/core';
import { Screen, ScreenOrder } from '../../../core/models';
import { ScreensApi } from '../../../core/services';
import { DisplayStore } from '../display-store';

/** All screens, shown and hidden. Provided by ScreensPanel, so it lives while the panel is open. */
@Injectable()
export class ScreensStore {
  private readonly screensApi = inject(ScreensApi);
  private readonly display = inject(DisplayStore);

  /** Enabled first, each group highest priority first. Null until loaded. */
  readonly screens = signal<Screen[] | null>(null);

  constructor() {
    // Loads now, then again on each display poll.
    effect(() => {
      this.display.version();
      this.load();
    });
  }

  /** Applied right away so a dropped row stays put; the server's answer follows. */
  arrange(order: ScreenOrder): void {
    const byId = new Map((this.screens() ?? []).map((s) => [s.id, s]));
    const place = (ids: string[], enabled: boolean) =>
      ids.flatMap((id) => (byId.has(id) ? [{ ...byId.get(id)!, enabled }] : []));
    this.screens.set([...place(order.enabled, true), ...place(order.disabled, false)]);
    this.screensApi.arrange(order).subscribe({
      next: (screens) => {
        this.screens.set(screens);
        this.display.refresh();
      },
      error: () => this.load(),
    });
  }

  /** Moves the screen to the top of the hidden list. */
  hide(screenId: string): void {
    const list = this.screens() ?? [];
    this.arrange({
      enabled: list.filter((s) => s.enabled && s.id !== screenId).map((s) => s.id),
      disabled: [screenId, ...list.filter((s) => !s.enabled).map((s) => s.id)],
    });
  }

  remove(screenId: string): void {
    this.screens.update((list) => list?.filter((s) => s.id !== screenId) ?? null);
    this.screensApi.delete(screenId).subscribe({
      next: () => this.display.refresh(),
      error: () => this.load(),
    });
  }

  private load(): void {
    this.screensApi.list().subscribe((screens) => this.screens.set(screens));
  }
}
