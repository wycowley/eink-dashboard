import { Injectable, effect, inject, signal } from '@angular/core';
import { ApiError } from '../../../core/api/api-error';
import { Automation, StateEntry } from '../../../core/models';
import { AutomationsApi, StateApi } from '../../../core/services';
import { DisplayStore } from '../display-store';

/** Every state value and the automations that write them. Provided by StatePanel. */
@Injectable()
export class StateStore {
  private readonly stateApi = inject(StateApi);
  private readonly automationsApi = inject(AutomationsApi);
  private readonly display = inject(DisplayStore);

  /** Sorted by key. Null until loaded. */
  readonly entries = signal<StateEntry[] | null>(null);
  readonly automations = signal<Automation[]>([]);
  /** The last failed action, by key. */
  readonly errors = signal<Record<string, string>>({});

  constructor() {
    // Loads now, then again on each display poll.
    effect(() => {
      this.display.version();
      this.load();
    });
  }

  load(): void {
    this.stateApi
      .list()
      .subscribe((entries) =>
        this.entries.set([...entries].sort((a, b) => a.key.localeCompare(b.key))),
      );
    this.automationsApi.list().subscribe((automations) => this.automations.set(automations));
  }

  set(key: string, value: unknown, done: () => void): void {
    this.stateApi.set(key, value).subscribe({
      next: (entry) => {
        this.clearError(key);
        this.entries.update((list) => list?.map((e) => (e.key === key ? entry : e)) ?? null);
        done();
        this.display.refresh();
      },
      error: (err: unknown) => this.fail(key, err),
    });
  }

  remove(key: string): void {
    this.entries.update((list) => list?.filter((e) => e.key !== key) ?? null);
    this.stateApi.delete(key).subscribe({
      next: () => this.display.refresh(),
      error: () => this.load(),
    });
  }

  fail(key: string, err: unknown): void {
    const text =
      err instanceof ApiError && typeof err.detail === 'string' ? err.detail : 'That didn’t work.';
    this.errors.update((all) => ({ ...all, [key]: text }));
  }

  clearError(key: string): void {
    this.errors.update(({ [key]: _, ...rest }) => rest);
  }
}
