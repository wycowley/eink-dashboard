import { Injectable, computed, inject, signal } from '@angular/core';
import { forkJoin } from 'rxjs';
import { ApiError } from '../../../core/api/api-error';
import { Connection, Tool, providedSecrets } from '../../../core/models';
import { ConnectionsApi, ToolsApi } from '../../../core/services';

export interface ConnectionView {
  connection: Connection;
  /** Tools that run with this connection's keys. */
  tools: Tool[];
  /** Keys its tools need that aren't stored yet. */
  missing: string[];
}

/** The user's connections and the tools using each. Provided by ConnectionsPanel. */
@Injectable()
export class ConnectionsStore {
  private readonly connectionsApi = inject(ConnectionsApi);
  private readonly toolsApi = inject(ToolsApi);

  private readonly connections = signal<Connection[] | null>(null);
  private readonly tools = signal<Tool[]>([]);
  /** The last failed action, by connection id. */
  readonly errors = signal<Record<string, string>>({});

  readonly views = computed<ConnectionView[] | null>(() => {
    const list = this.connections();
    if (!list) return null;
    return list.map((connection) => {
      const tools = this.tools().filter((t) => t.connection_id === connection.id);
      const needed = new Set(tools.flatMap((t) => t.secrets));
      const provided = providedSecrets(connection);
      const missing = [...needed].filter((name) => !provided.includes(name));
      return { connection, tools, missing };
    });
  });

  constructor() {
    this.load();
  }

  load(): void {
    forkJoin([this.connectionsApi.list(), this.toolsApi.list()]).subscribe(([connections, tools]) => {
      this.connections.set(connections);
      this.tools.set(tools);
    });
  }

  setSecret(connection: Connection, name: string, value: string, done: () => void): void {
    this.connectionsApi.setSecret(connection.id, name, value).subscribe({
      next: () => {
        this.clearError(connection.id);
        done();
        this.load();
      },
      error: (err: unknown) => this.fail(connection.id, err),
    });
  }

  remove(connection: Connection): void {
    this.connectionsApi.delete(connection.id).subscribe({
      next: () => this.load(),
      error: (err: unknown) => this.fail(connection.id, err),
    });
  }

  private fail(id: string, err: unknown): void {
    const text =
      err instanceof ApiError && typeof err.detail === 'string' ? err.detail : 'That didn’t work.';
    this.errors.update((all) => ({ ...all, [id]: text }));
  }

  private clearError(id: string): void {
    this.errors.update(({ [id]: _, ...rest }) => rest);
  }
}
