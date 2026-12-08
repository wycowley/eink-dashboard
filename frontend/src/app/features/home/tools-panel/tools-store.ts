import { Injectable, inject, signal } from '@angular/core';
import { forkJoin } from 'rxjs';
import { ApiError } from '../../../core/api/api-error';
import { Connection, Namespace, Tool } from '../../../core/models';
import { ConnectionsApi, NamespacesApi, ToolsApi } from '../../../core/services';

/** Why the server refused to delete a tool, in plain words. */
function removeError(detail: unknown): string {
  if (typeof detail === 'string') return detail;
  const automations = (detail as { automations?: unknown } | null)?.automations;
  if (Array.isArray(automations) && automations.length) {
    const names = automations.map((n) => `“${n}”`).join(', ');
    const one = automations.length === 1;
    return `Used by the automation${one ? '' : 's'} ${names}. Delete or change ${one ? 'it' : 'them'} first.`;
  }
  return 'Couldn’t delete it.';
}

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
  /** Why deleting a tool failed, by id. */
  readonly removeErrors = signal<Record<string, string>>({});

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

  remove(tool: Tool): void {
    this.removeErrors.update(({ [tool.id]: _, ...rest }) => rest);
    this.toolsApi.delete(tool.id).subscribe({
      next: () => this.tools.update((all) => all?.filter((t) => t.id !== tool.id) ?? null),
      error: (err: unknown) => {
        const error = removeError(err instanceof ApiError ? err.detail : null);
        this.removeErrors.update((all) => ({ ...all, [tool.id]: error }));
      },
    });
  }

  private finish(id: string, result: TryResult): void {
    this.trying.set(null);
    this.results.update((all) => ({ ...all, [id]: result }));
  }
}
