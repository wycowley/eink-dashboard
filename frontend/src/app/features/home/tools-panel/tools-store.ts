import { Injectable, inject, signal } from '@angular/core';
import { forkJoin } from 'rxjs';
import { ApiError } from '../../../core/api/api-error';
import { Connection, Namespace, Tool } from '../../../core/models';
import { ConnectionsApi, NamespacesApi, ToolsApi } from '../../../core/services';

export type TryResult = { ok: true; output: unknown } | { ok: false; error: string };

/** Every tool, by namespace, and the results of trying them. Provided by ToolsPanel. */
@Injectable()
export class ToolsStore {
  private readonly toolsApi = inject(ToolsApi);
  private readonly namespacesApi = inject(NamespacesApi);
  private readonly connectionsApi = inject(ConnectionsApi);

  /** Null until loaded. */
  readonly tools = signal<Tool[] | null>(null);
  readonly namespaces = signal<Namespace[]>([]);
  readonly connections = signal<Connection[]>([]);
  /** The last try of each tool, by id. */
  readonly results = signal<Record<string, TryResult>>({});
  readonly trying = signal<string | null>(null);

  constructor() {
    forkJoin([
      this.toolsApi.list(),
      this.namespacesApi.list(),
      this.connectionsApi.list(),
    ]).subscribe(([tools, namespaces, connections]) => {
      this.namespaces.set(namespaces);
      this.connections.set(connections);
      this.tools.set(tools);
    });
  }

  /** Runs it once without saving anything. */
  try(tool: Tool, inputs: Record<string, unknown>): void {
    this.trying.set(tool.id);
    this.toolsApi.test(tool.id, inputs).subscribe({
      next: (output) => this.finish(tool.id, { ok: true, output }),
      error: (err: unknown) => {
        const detail = err instanceof ApiError ? err.detail : null;
        const error = typeof detail === 'string' ? detail : 'That didn’t work.';
        this.finish(tool.id, { ok: false, error });
      },
    });
  }

  private finish(id: string, result: TryResult): void {
    this.trying.set(null);
    this.results.update((all) => ({ ...all, [id]: result }));
  }
}
