import { Component, computed, inject, signal } from '@angular/core';
import { Connection, ConnectionStatus } from '../../../core/models';
import { Badge, Tone } from '../../../shared/badge';
import { Clock } from '../../../shared/clock';
import { JsonView } from '../../../shared/json-view';
import { ago } from '../../../shared/relative-time';
import { AdminStore } from '../admin-store';
import { pretty } from './format';

const STATUS_TONE: Record<ConnectionStatus, Tone> = {
  connected: 'ok',
  expiring: 'warn',
  needs_reauth: 'err',
  error: 'err',
};

@Component({
  selector: 'app-connections-tab',
  imports: [Badge, JsonView],
  templateUrl: './connections-tab.html',
})
export class ConnectionsTab {
  protected readonly store = inject(AdminStore);
  private readonly clock = inject(Clock);

  /** Display rows: each connection plus its formatted fields. Re-derives every clock tick. */
  protected readonly rows = computed(() => {
    const now = this.clock.now();
    return this.store.connections().map((connection) => ({
      connection,
      statusTone: STATUS_TONE[connection.status],
      lastOkAgo: ago(connection.last_ok_at, now),
    }));
  });
  protected readonly open = signal<string | null>(null);

  protected toggle(id: string): void {
    this.open.update((k) => (k === id ? null : id));
  }

  protected create(): void {
    this.store.prefill({
      method: 'POST',
      path: '/connections',
      body: pretty({ type: 'api_key', provider: 'example', display_name: 'Example' }),
    });
  }

  protected setSecret(c: Connection): void {
    this.store.prefill({
      method: 'PUT',
      path: `/connections/${c.id}/secrets/${this.suggestedSecretName(c)}`,
      body: pretty({ value: '' }),
    });
  }

  /** A secret a linked tool needs (missing ones first), else one it already has. */
  private suggestedSecretName(c: Connection): string {
    const needed = this.store
      .tools()
      .filter((t) => t.connection_id === c.id)
      .flatMap((t) => t.secrets);
    return (
      needed.find((name) => !c.secret_names.includes(name)) ??
      needed[0] ??
      c.secret_names[0] ??
      'service_api_key'
    );
  }
}
