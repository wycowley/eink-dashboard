import { Injectable, effect, inject, signal } from '@angular/core';
import { UsageSummary } from '../../../../core/models';
import { UsageApi } from '../../../../core/services';

/** Token usage and cost for the chosen range. Provided by Usage. */
@Injectable()
export class UsageStore {
  private readonly api = inject(UsageApi);

  readonly days = signal(30);
  /** Null until the current range has loaded. */
  readonly summary = signal<UsageSummary | null>(null);
  readonly error = signal<string | null>(null);

  constructor() {
    effect(() => this.load(this.days()));
  }

  load(days: number): void {
    this.error.set(null);
    this.api.summary(days).subscribe({
      next: (summary) => {
        if (summary.days === this.days()) this.summary.set(summary);
      },
      error: () => this.error.set("Couldn't load usage."),
    });
  }
}
