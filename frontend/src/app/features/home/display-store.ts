import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { switchMap, timer } from 'rxjs';
import { DisplayStatus } from '../../core/models';
import { DisplayApi } from '../../core/services';

const POLL_MS = 30_000;

/**
 * What the display is showing. Provided by Home and shared by its sections;
 * anything that changes the display calls `refresh()`.
 */
@Injectable()
export class DisplayStore {
  private readonly displayApi = inject(DisplayApi);

  readonly status = signal<DisplayStatus | null>(null);
  /** Bumped on every poll so live previews pick up new state. */
  readonly version = signal(0);

  readonly activeId = computed(() => this.status()?.screen_id ?? null);
  readonly activeName = computed(
    () => this.status()?.screens.find((s) => s.id === this.activeId())?.name ?? '',
  );
  /** Loaded, and nothing to show. */
  readonly empty = computed(() => this.status()?.screen_id === null);

  constructor() {
    const poll = timer(0, POLL_MS)
      .pipe(switchMap(() => this.displayApi.status()))
      .subscribe((status) => {
        this.status.set(status);
        this.version.update((v) => v + 1);
      });
    inject(DestroyRef).onDestroy(() => poll.unsubscribe());
  }

  /** Pins the screen for 15 minutes. */
  show(screenId: string): void {
    if (screenId === this.activeId()) return;
    this.displayApi.pin(screenId).subscribe((status) => this.status.set(status));
  }

  /** Also reloads the previews, since what changed may be a screen's content. */
  refresh(): void {
    this.displayApi.status().subscribe((status) => {
      this.status.set(status);
      this.version.update((v) => v + 1);
    });
  }
}
