import { Component, computed, inject, signal } from '@angular/core';
import { RawResponse } from '../../../core/api/api-client';
import { Badge, Tone } from '../../../shared/badge';
import { JsonView } from '../../../shared/json-view';
import { AdminStore, ConsoleDraft } from '../admin-store';
import { RawRequest } from './raw-request';

interface HistoryItem extends ConsoleDraft {
  status: number;
}

const HISTORY_MAX = 15;

@Component({
  selector: 'app-request-console',
  imports: [Badge, JsonView],
  templateUrl: './request-console.html',
  styleUrl: './request-console.css',
})
export class RequestConsole {
  protected readonly store = inject(AdminStore);
  private readonly raw = inject(RawRequest);

  protected readonly methods = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'];
  protected readonly draft = this.store.draft;
  protected readonly hasBody = computed(() => !['GET', 'DELETE'].includes(this.draft().method));

  protected readonly response = signal<RawResponse | null>(null);
  protected readonly error = signal<string | null>(null);
  protected readonly sending = signal(false);
  /** In memory only: cleared when the page reloads. */
  protected readonly history = signal<HistoryItem[]>([]);

  protected update(patch: Partial<ConsoleDraft>): void {
    this.draft.update((d) => ({ ...d, ...patch }));
  }

  protected send(): void {
    const draft = this.draft();
    this.error.set(null);
    let body: unknown = undefined;
    if (this.hasBody() && draft.body.trim()) {
      try {
        body = JSON.parse(draft.body);
      } catch (e) {
        this.error.set(`Body isn't valid JSON: ${(e as Error).message}`);
        return;
      }
    }
    const path = draft.path.startsWith('/') ? draft.path : `/${draft.path}`;
    this.sending.set(true);
    this.raw.send(draft.method, path, body).subscribe((res) => {
      this.sending.set(false);
      this.response.set(res);
      const item = { ...draft, path, status: res.status };
      this.history.update((h) =>
        [
          item,
          ...h.filter((x) => x.method !== item.method || x.path !== item.path || x.body !== item.body),
        ].slice(0, HISTORY_MAX),
      );
      if (draft.method !== 'GET') this.store.load();
    });
  }

  protected load(item: HistoryItem): void {
    this.draft.set({ method: item.method, path: item.path, body: item.body });
  }

  protected tone(status: number): Tone {
    if (status >= 200 && status < 300) return 'ok';
    if (status >= 300 && status < 500) return 'warn';
    return 'err';
  }
}
