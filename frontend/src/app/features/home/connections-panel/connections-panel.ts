import { Component, inject, signal } from '@angular/core';
import { Connection } from '../../../core/models';
import { humanize, since } from '../../../shared/relative-time';
import { ConnectionView, ConnectionsStore } from './connections-store';

/** `wmata_api_key` → "API key". */
function keyLabel(name: string): string {
  if (name.endsWith('api_key')) return 'API key';
  if (name.endsWith('token')) return 'Token';
  if (name.endsWith('url')) return 'Private link';
  return humanize(name);
}

const USES_SHOWN = 5;

/** Every connected service: whether it works, what uses it, and its keys (write-only). */
@Component({
  selector: 'app-connections-panel',
  providers: [ConnectionsStore],
  templateUrl: './connections-panel.html',
  styleUrl: './connections-panel.css',
})
export class ConnectionsPanel {
  protected readonly store = inject(ConnectionsStore);

  /** The key being replaced or added, as "connectionId/name". */
  protected readonly editing = signal<string | null>(null);
  /** The connection whose remove button is asking for a second click. */
  protected readonly confirming = signal<string | null>(null);
  /** Connections whose full list of uses is showing. */
  protected readonly showAllUses = signal<ReadonlySet<string>>(new Set());

  protected readonly keyLabel = keyLabel;
  protected readonly humanize = humanize;

  protected status(view: ConnectionView): { text: string; tone: 'ok' | 'warn' } {
    const c = view.connection;
    if (view.missing.length) return { text: 'Needs a key', tone: 'warn' };
    if (this.signedIn(c) && c.status === 'needs_reauth') {
      return { text: 'Signed out. Reconnect to keep it working.', tone: 'warn' };
    }
    switch (c.status) {
      case 'needs_reauth':
        return { text: 'Its key was rejected. Replace it below.', tone: 'warn' };
      case 'error':
        return { text: 'Couldn’t reach it last time. It will keep trying.', tone: 'warn' };
      case 'expiring':
        return { text: 'Needs reconnecting soon', tone: 'warn' };
      default:
        return {
          text: c.last_ok_at ? `Working · last used ${since(c.last_ok_at)}` : 'Ready',
          tone: 'ok',
        };
    }
  }

  /** OAuth and MCP connections sign in on the provider's page instead of taking keys. */
  protected signedIn(connection: Connection): boolean {
    return connection.type === 'oauth' || connection.type === 'mcp';
  }

  /** Signed-in connections keep tokens, not keys to paste, so only their missing ones show. */
  protected keys(view: ConnectionView): { name: string; saved: boolean }[] {
    const signedIn = this.signedIn(view.connection);
    return [
      ...(signedIn ? [] : view.connection.secret_names.map((name) => ({ name, saved: true }))),
      ...view.missing.map((name) => ({ name, saved: false })),
    ];
  }

  /** The first few uses, and how many more are hidden. */
  protected uses(view: ConnectionView): { text: string; more: number } {
    const names = view.tools.map((t) => humanize(t.name));
    const all = this.showAllUses().has(view.connection.id);
    const shown = all ? names : names.slice(0, USES_SHOWN);
    return { text: shown.join(', '), more: names.length - shown.length };
  }

  protected showUses(id: string): void {
    this.showAllUses.update((ids) => new Set(ids).add(id));
  }

  protected edit(connection: Connection, name: string): void {
    this.editing.set(`${connection.id}/${name}`);
  }

  protected isEditing(connection: Connection, name: string): boolean {
    return this.editing() === `${connection.id}/${name}`;
  }

  protected save(
    event: Event,
    connection: Connection,
    name: string,
    field: HTMLInputElement,
  ): void {
    event.preventDefault();
    const value = field.value.trim();
    if (!value) return field.focus();
    this.store.setSecret(connection, name, value, () => this.editing.set(null));
  }
}
