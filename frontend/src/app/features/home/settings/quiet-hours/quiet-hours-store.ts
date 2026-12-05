import { Injectable, inject, signal } from '@angular/core';
import { QuietHours, QuietHoursStatus } from '../../../../core/models';
import { SettingsApi } from '../../../../core/services';

/** The daily window when interval automations pause. Provided by QuietHours. */
@Injectable()
export class QuietHoursStore {
  private readonly api = inject(SettingsApi);

  /** Null until loaded. */
  readonly value = signal<QuietHoursStatus | null>(null);
  readonly error = signal<string | null>(null);

  constructor() {
    this.api.quietHours().subscribe({
      next: (value) => this.value.set(value),
      error: () => this.error.set("Couldn't load quiet hours."),
    });
  }

  /** Shows the change at once and keeps the last saved value if saving fails. */
  update(change: Partial<QuietHours>): void {
    const before = this.value();
    if (!before) return;
    const next = { ...before, ...change };
    this.value.set(next);
    this.error.set(null);
    const { enabled, start, end } = next;
    this.api.setQuietHours({ enabled, start, end }).subscribe({
      next: (saved) => this.value.set(saved),
      error: () => {
        this.value.set(before);
        this.error.set("Couldn't save. Try again.");
      },
    });
  }
}
