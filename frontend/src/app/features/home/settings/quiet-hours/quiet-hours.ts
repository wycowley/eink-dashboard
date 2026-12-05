import { Component, computed, inject } from '@angular/core';
import { QuietHoursStore } from './quiet-hours-store';

/** Toggle and times for the daily quiet window. */
@Component({
  selector: 'app-quiet-hours',
  providers: [QuietHoursStore],
  templateUrl: './quiet-hours.html',
  styleUrls: ['../section.css', './quiet-hours.css'],
})
export class QuietHours {
  protected readonly store = inject(QuietHoursStore);

  protected readonly vm = computed(() => {
    const value = this.store.value();
    if (!value) return null;
    const start = clock(value.start);
    const end = clock(value.end);
    let status: string;
    if (!value.enabled) status = 'Off. Automations run around the clock.';
    else if (value.start === value.end) status = 'Pick different start and end times.';
    else if (value.active) status = `Quiet now, until ${end}.`;
    else status = `Every day from ${start} to ${end}.`;
    return { ...value, status, quietNow: value.enabled && value.active };
  });

  protected toggle(event: Event): void {
    this.store.update({ enabled: (event.target as HTMLInputElement).checked });
  }

  protected setTime(field: 'start' | 'end', event: Event): void {
    const value = (event.target as HTMLInputElement).value;
    if (value) this.store.update({ [field]: value });
  }
}

/** "22:00" → "10:00 PM", in the viewer's locale. */
function clock(hhmm: string): string {
  const [h, m] = hhmm.split(':').map(Number);
  return new Date(2000, 0, 1, h, m).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}
