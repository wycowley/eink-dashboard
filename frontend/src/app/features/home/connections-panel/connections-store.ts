import { DestroyRef, Injectable, computed, inject, signal } from '@angular/core';
import { forkJoin } from 'rxjs';
import { ApiError } from '../../../core/api/api-error';
import { Connection, SignIn, Tool, providedSecrets } from '../../../core/models';
import { ConnectionsApi, ToolsApi } from '../../../core/services';

const POLL_MS = 2000;

const SIGN_IN_PROBLEMS: Partial<Record<SignIn['status'], string>> = {
  declined: 'The sign-in was declined.',
  timed_out: 'The sign-in took too long. Try again.',
  failed: 'Couldn’t reconnect.',
};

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
  /** Connections waiting for the user to finish signing in. */
  readonly signingIn = signal<ReadonlySet<string>>(new Set());
  private readonly polls = new Map<string, ReturnType<typeof setInterval>>();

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
    inject(DestroyRef).onDestroy(() => this.polls.forEach((poll) => clearInterval(poll)));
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

  /**
   * Sign in again. The tab opens on the click, before the server answers, so popup
   * blockers allow it.
   */
  reconnect(connection: Connection): void {
    const id = connection.id;
    const tab = window.open('', '_blank');
    if (tab) {
      tab.document.title = 'Signing in…';
      tab.document.body.style.cssText = 'font-family:system-ui,sans-serif;margin:20vh auto;max-width:28rem';
      tab.document.body.textContent = `Opening the sign-in page for ${connection.display_name}…`;
      tab.opener = null;
    }
    this.clearError(id);
    this.setSigningIn(id, true);
    this.connectionsApi.startSignIn(id, window.location.origin).subscribe({
      next: (signIn) => {
        if (signIn.status === 'signing_in' && signIn.url) {
          if (tab) tab.location.href = signIn.url;
          else window.open(signIn.url, '_blank', 'noopener');
          this.poll(id);
        } else {
          tab?.close();
          this.finish(id, signIn);
        }
      },
      error: (err: unknown) => {
        tab?.close();
        this.setSigningIn(id, false);
        this.fail(id, err);
      },
    });
  }

  private poll(id: string): void {
    clearInterval(this.polls.get(id));
    this.polls.set(
      id,
      setInterval(() => {
        this.connectionsApi.getSignIn(id).subscribe({
          next: (signIn) => {
            if (signIn.status !== 'signing_in') this.finish(id, signIn);
          },
          error: (err: unknown) => {
            this.stopPolling(id);
            this.setSigningIn(id, false);
            this.fail(id, err);
          },
        });
      }, POLL_MS),
    );
  }

  private finish(id: string, signIn: SignIn): void {
    this.stopPolling(id);
    this.setSigningIn(id, false);
    const problem = SIGN_IN_PROBLEMS[signIn.status];
    if (problem) {
      this.errors.update((all) => ({ ...all, [id]: signIn.error ? `${problem} ${signIn.error}` : problem }));
    }
    this.load();
  }

  private stopPolling(id: string): void {
    clearInterval(this.polls.get(id));
    this.polls.delete(id);
  }

  private setSigningIn(id: string, on: boolean): void {
    this.signingIn.update((ids) => {
      const next = new Set(ids);
      if (on) next.add(id);
      else next.delete(id);
      return next;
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
