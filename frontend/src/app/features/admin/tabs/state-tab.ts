import { Component, computed, inject, signal } from '@angular/core';
import { StateEntry } from '../../../core/models';
import { Badge } from '../../../shared/badge';
import { Clock } from '../../../shared/clock';
import { JsonView } from '../../../shared/json-view';
import { ago } from '../../../shared/relative-time';
import { AdminStore } from '../admin-store';
import { preview, pretty } from './format';

@Component({
  selector: 'app-state-tab',
  imports: [Badge, JsonView],
  templateUrl: './state-tab.html',
})
export class StateTab {
  protected readonly store = inject(AdminStore);
  private readonly clock = inject(Clock);

  protected readonly filter = signal('');
  protected readonly open = signal<string | null>(null);
  /** Display rows: filtered entries plus their formatted fields. Re-derives every clock tick. */
  protected readonly rows = computed(() => {
    const now = this.clock.now();
    return this.store
      .state()
      .filter((e) => e.key.includes(this.filter()))
      .map((entry) => ({
        entry,
        valuePreview: preview(entry.value),
        updatedAgo: ago(entry.updated_at, now),
      }));
  });

  protected toggle(key: string): void {
    this.open.update((k) => (k === key ? null : key));
  }

  protected newKey(): void {
    this.store.prefill({ method: 'PUT', path: '/state/my.key', body: pretty({ value: 'hello' }) });
  }

  protected edit(e: StateEntry): void {
    this.store.prefill({ method: 'PUT', path: `/state/${e.key}`, body: pretty({ value: e.value }) });
  }

  protected remove(e: StateEntry): void {
    this.store.prefill({ method: 'DELETE', path: `/state/${e.key}`, body: '' });
  }
}
