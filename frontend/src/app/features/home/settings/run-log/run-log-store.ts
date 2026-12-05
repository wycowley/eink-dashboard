import { DestroyRef, Injectable, effect, inject, signal, untracked } from '@angular/core';
import { AutomationRun } from '../../../../core/models';
import { RunsApi } from '../../../../core/services';

const PAGE = 50;
const POLL_MS = 15_000;

/** Recent automation runs, newest first, paged back as the list scrolls. Provided by RunLog. */
@Injectable()
export class RunLogStore {
  private readonly api = inject(RunsApi);

  readonly errorsOnly = signal(false);
  /** Null until the first page loads. */
  readonly runs = signal<AutomationRun[] | null>(null);
  readonly loading = signal(false);
  /** Nothing older is left. */
  readonly done = signal(false);
  readonly error = signal<string | null>(null);

  constructor() {
    effect(() => {
      this.errorsOnly();
      untracked(() => this.reset());
    });
    const timer = setInterval(() => this.pollNewest(), POLL_MS);
    inject(DestroyRef).onDestroy(() => clearInterval(timer));
  }

  loadMore(): void {
    const runs = this.runs();
    if (this.loading() || this.done() || !runs) return;
    this.fetch(runs.at(-1)?.started_at);
  }

  private reset(): void {
    this.runs.set(null);
    this.done.set(false);
    this.loading.set(false);
    this.fetch();
  }

  private fetch(before?: string): void {
    const errorsOnly = this.errorsOnly();
    this.loading.set(true);
    this.error.set(null);
    this.api.list({ limit: PAGE, before, errorsOnly }).subscribe({
      next: (page) => {
        if (errorsOnly !== this.errorsOnly()) return;
        this.runs.update((runs) => [...(before ? (runs ?? []) : []), ...page]);
        this.done.set(page.length < PAGE);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set("Couldn't load activity.");
      },
    });
  }

  /** Adds runs that finished since the newest one shown. */
  private pollNewest(): void {
    const runs = this.runs();
    if (!runs || this.loading()) return;
    const errorsOnly = this.errorsOnly();
    this.api.list({ limit: PAGE, errorsOnly }).subscribe((page) => {
      if (errorsOnly !== this.errorsOnly()) return;
      this.runs.update((current) => {
        if (!current) return current;
        const known = new Set(current.map((r) => r.id));
        const fresh = page.filter((r) => !known.has(r.id));
        return fresh.length ? [...fresh, ...current] : current;
      });
    });
  }
}
