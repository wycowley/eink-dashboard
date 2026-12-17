import { Component, computed, inject } from '@angular/core';
import { TimezoneStore } from './timezone-store';

/** Picks the timezone that schedules, quiet hours and the display's clock use. */
@Component({
  selector: 'app-timezone',
  providers: [TimezoneStore],
  templateUrl: './timezone.html',
  styleUrls: ['../section.css', './timezone.css'],
})
export class Timezone {
  protected readonly store = inject(TimezoneStore);
  private readonly browserZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  protected readonly vm = computed(() => {
    const value = this.store.value();
    if (!value) return null;
    const zones = new Set(Intl.supportedValuesOf('timeZone'));
    if (value.timezone) zones.add(value.timezone);
    const system = value.timezone ? null : value.effective;
    return {
      selected: value.timezone ?? '',
      systemLabel: system ? `Pi's system timezone (${place(system)})` : "Pi's system timezone",
      zones: [...zones].sort().map((zone) => ({ zone, label: place(zone) })),
      clock: piClock(value.now),
      suggest:
        this.browserZone && this.browserZone !== value.effective ? this.browserZone : null,
    };
  });

  protected place = place;

  protected choose(event: Event): void {
    this.store.set((event.target as HTMLSelectElement).value || null);
  }
}

/** "America/Los_Angeles" → "America / Los Angeles". */
function place(zone: string): string {
  return zone.replaceAll('_', ' ').replaceAll('/', ' / ');
}

/** The Pi's wall-clock time from its ISO string, without converting to the viewer's zone. */
function piClock(iso: string): string {
  const [h, m] = iso.slice(11, 16).split(':').map(Number);
  return new Date(2000, 0, 1, h, m).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}
