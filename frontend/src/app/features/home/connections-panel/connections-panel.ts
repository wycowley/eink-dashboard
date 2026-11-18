import { Component, inject, signal } from '@angular/core';
import { Connection } from '../../../core/models';
import { ConnectionView, ConnectionsStore } from './connections-store';

/** `metro_next_trains` → "Metro next trains". */
function humanize(name: string): string {
  const words = name.replace(/_+/g, ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** `wmata_api_key` → "API key". */
function keyLabel(name: string): string {
  if (name.endsWith('api_key')) return 'API key';
  if (name.endsWith('token')) return 'Token';
  if (name.endsWith('url')) return 'Private link';
  return humanize(name);
}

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

  protected readonly keyLabel = keyLabel;
  protected readonly humanize = humanize;

  protected status(view: ConnectionView): { text: string; tone: 'ok' | 'warn' } {
    const c = view.connection;
    if (view.missing.length) return { text: 'Needs a key', tone: 'warn' };
    switch (c.status) {
      case 'needs_reauth':
        return { text: 'Its key was rejected. Replace it below.', tone: 'warn' };
      case 'error':
        return { text: 'Couldn’t reach it last time. It will keep trying.', tone: 'warn' };
      case 'expiring':
        return { text: 'Needs reconnecting soon', tone: 'warn' };
      default:
        return { text: c.last_ok_at ? `Working · last used ${since(c.last_ok_at)}` : 'Ready', tone: 'ok' };
    }
  }

  protected keys(view: ConnectionView): { name: string; saved: boolean }[] {
    return [
      ...view.connection.secret_names.map((name) => ({ name, saved: true })),
      ...view.missing.map((name) => ({ name, saved: false })),
    ];
  }

  protected edit(connection: Connection, name: string): void {
    this.editing.set(`${connection.id}/${name}`);
  }

  protected isEditing(connection: Connection, name: string): boolean {
    return this.editing() === `${connection.id}/${name}`;
  }

  protected save(event: Event, connection: Connection, name: string, field: HTMLInputElement): void {
    event.preventDefault();
    const value = field.value.trim();
    if (!value) return field.focus();
    this.store.setSecret(connection, name, value, () => this.editing.set(null));
  }
}

/** "just now", "5 min ago", "3 h ago", "2 days ago". */
function since(iso: string): string {
  const minutes = (Date.now() - new Date(iso).getTime()) / 60_000;
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${Math.floor(minutes)} min ago`;
  if (minutes < 60 * 24) return `${Math.floor(minutes / 60)} h ago`;
  const days = Math.floor(minutes / (60 * 24));
  return days === 1 ? 'yesterday' : `${days} days ago`;
}
