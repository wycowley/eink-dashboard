import { DestroyRef, Injectable, effect, inject, signal, untracked } from '@angular/core';
import { forkJoin } from 'rxjs';
import { ApiError } from '../../core/api/api-error';
import {
  Automation,
  Connection,
  Health,
  Namespace,
  StateEntry,
  Tool,
} from '../../core/models';
import {
  AutomationsApi,
  ConnectionsApi,
  HealthApi,
  NamespacesApi,
  StateApi,
  ToolsApi,
} from '../../core/services';

export interface ConsoleDraft {
  method: string;
  path: string;
  body: string;
}

const REFRESH_MS = 3000;

/**
 * State for the admin page: every resource list, polling, and the console draft
 * that table buttons fill in. Provided by the Admin component, so it lives and
 * dies with the page and keeps nothing between visits.
 */
@Injectable()
export class AdminStore {
  private readonly healthApi = inject(HealthApi);
  private readonly stateApi = inject(StateApi);
  private readonly automationsApi = inject(AutomationsApi);
  private readonly toolsApi = inject(ToolsApi);
  private readonly connectionsApi = inject(ConnectionsApi);
  private readonly namespacesApi = inject(NamespacesApi);

  readonly refreshMs = REFRESH_MS;

  readonly health = signal<Health | null>(null);
  readonly state = signal<StateEntry[]>([]);
  readonly automations = signal<Automation[]>([]);
  readonly tools = signal<Tool[]>([]);
  readonly connections = signal<Connection[]>([]);
  readonly namespaces = signal<Namespace[]>([]);

  readonly loadError = signal<string | null>(null);
  readonly lastLoaded = signal<string | null>(null);
  readonly autoRefresh = signal(true);
  /** Ids of automations with a "Run now" in flight. */
  readonly running = signal<ReadonlySet<string>>(new Set());

  readonly draft = signal<ConsoleDraft>({ method: 'GET', path: '/state', body: '' });

  constructor() {
    // Load now, then poll while auto-refresh is on.
    effect((onCleanup) => {
      untracked(() => this.load());
      if (!this.autoRefresh()) return;
      const id = setInterval(() => this.load(), REFRESH_MS);
      onCleanup(() => clearInterval(id));
    });
    inject(DestroyRef).onDestroy(() => this.running.set(new Set()));
  }

  load(): void {
    forkJoin({
      health: this.healthApi.get(),
      state: this.stateApi.list(),
      automations: this.automationsApi.list(),
      tools: this.toolsApi.list(),
      connections: this.connectionsApi.list(),
      namespaces: this.namespacesApi.list(),
    }).subscribe({
      next: (d) => {
        this.health.set(d.health);
        this.state.set(d.state);
        this.automations.set(d.automations);
        this.tools.set(d.tools);
        this.connections.set(d.connections);
        this.namespaces.set(d.namespaces);
        this.loadError.set(null);
        this.lastLoaded.set(new Date().toISOString());
      },
      error: (err: unknown) => {
        this.health.set(null);
        this.loadError.set(err instanceof ApiError ? err.message : String(err));
      },
    });
  }

  runAutomation(id: string): void {
    this.running.update((s) => new Set(s).add(id));
    this.automationsApi.run(id).subscribe({
      error: (err: unknown) =>
        this.loadError.set(err instanceof ApiError ? err.message : String(err)),
      complete: () => this.load(),
    }).add(() =>
      this.running.update((s) => {
        const next = new Set(s);
        next.delete(id);
        return next;
      }),
    );
  }

  /** Fill in the request console (without sending). */
  prefill(draft: ConsoleDraft): void {
    this.draft.set(draft);
  }
}
