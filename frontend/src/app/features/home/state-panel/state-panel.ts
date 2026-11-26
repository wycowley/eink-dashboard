import { Component, computed, inject, signal } from '@angular/core';
import { StateEntry } from '../../../core/models';
import { Clock } from '../../../shared/clock';
import { since } from '../../../shared/relative-time';
import { StateStore } from './state-store';

/** A one-line glimpse of a value. */
function summarize(value: unknown): string {
  if (value === null || value === undefined) return 'Empty';
  if (typeof value === 'string') return value || 'Empty text';
  if (typeof value !== 'object') return String(value);
  if (Array.isArray(value)) return value.length === 1 ? '1 item' : `${value.length} items`;
  const fields = Object.entries(value);
  const simple = fields.filter(([, v]) => v === null || typeof v !== 'object');
  if (!simple.length) return `${fields.length} fields`;
  return simple
    .slice(0, 3)
    .map(([k, v]) => `${k}: ${String(v)}`)
    .join(' · ');
}

/**
 * Everything screens can show: each value, what wrote it and when. Values can be
 * changed or cleared by hand, e.g. to try a screen.
 */
@Component({
  selector: 'app-state-panel',
  providers: [StateStore],
  templateUrl: './state-panel.html',
  styleUrls: ['../panel.css', './state-panel.css'],
})
export class StatePanel {
  protected readonly store = inject(StateStore);
  private readonly clock = inject(Clock);

  protected readonly open = signal<string | null>(null);
  protected readonly editing = signal<string | null>(null);
  protected readonly confirming = signal<string | null>(null);
  protected readonly filter = signal('');

  protected readonly rows = computed(() => {
    const entries = this.store.entries();
    if (!entries) return null;
    const now = this.clock.now();
    const names = new Map(this.store.automations().map((a) => [`automation:${a.id}`, a.name]));
    const query = this.filter().trim().toLowerCase();
    return entries
      .filter((e) => !query || e.key.toLowerCase().includes(query))
      .map((e) => ({
        key: e.key,
        summary: summarize(e.value),
        json: JSON.stringify(e.value, null, 2),
        stale: e.stale,
        meta: [this.sourceText(e, names), since(e.updated_at, now)].filter(Boolean).join(' · '),
        open: this.open() === e.key,
        editing: this.editing() === e.key,
        confirming: this.confirming() === e.key,
        error: this.store.errors()[e.key] ?? null,
      }));
  });

  protected toggle(key: string): void {
    this.open.set(this.open() === key ? null : key);
    this.editing.set(null);
  }

  protected save(event: Event, key: string, field: HTMLTextAreaElement): void {
    event.preventDefault();
    let value: unknown;
    try {
      value = JSON.parse(field.value);
    } catch {
      // Plain text is fine too.
      value = field.value;
    }
    this.store.set(key, value, () => this.editing.set(null));
  }

  private sourceText(entry: StateEntry, names: Map<string, string>): string {
    const source = entry.source ?? '';
    if (source === 'user') return 'Set by you';
    if (source.startsWith('system')) return 'Built in';
    if (names.has(source)) return `From ${names.get(source)}`;
    if (source.startsWith('automation:')) return 'From a removed automation';
    return source ? `From ${source}` : '';
  }
}
