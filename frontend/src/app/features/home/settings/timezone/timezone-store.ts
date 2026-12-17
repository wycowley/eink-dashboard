import { Injectable, inject, signal } from '@angular/core';
import { TimezoneStatus } from '../../../../core/models';
import { SettingsApi } from '../../../../core/services';

/** The timezone the Pi keeps time in. Provided by Timezone. */
@Injectable()
export class TimezoneStore {
  private readonly api = inject(SettingsApi);

  /** Null until loaded. */
  readonly value = signal<TimezoneStatus | null>(null);
  readonly saving = signal(false);
  readonly error = signal<string | null>(null);

  constructor() {
    this.api.timezone().subscribe({
      next: (value) => this.value.set(value),
      error: () => this.error.set("Couldn't load the timezone."),
    });
  }

  /** Null goes back to the Pi's system timezone. */
  set(timezone: string | null): void {
    this.saving.set(true);
    this.error.set(null);
    this.api.setTimezone({ timezone }).subscribe({
      next: (saved) => {
        this.value.set(saved);
        this.saving.set(false);
      },
      error: () => {
        this.saving.set(false);
        this.error.set("Couldn't save. Try again.");
      },
    });
  }
}
