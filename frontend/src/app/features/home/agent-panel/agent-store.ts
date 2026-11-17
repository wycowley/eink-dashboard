import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, Subscription, map, of, switchMap, tap } from 'rxjs';
import { ApiError } from '../../../core/api/api-error';
import { AgentEvent, Thread, ThreadDetail } from '../../../core/models';
import { ThreadsApi } from '../../../core/services';
import { DisplayStore } from '../display-store';

export type AgentPart =
  | { kind: 'text'; text: string }
  | { kind: 'tool'; callId: string; name: string; state: 'running' | 'done' | 'failed' };

export interface AgentMessage {
  id: number;
  role: 'user' | 'agent';
  /** A user message is one text part. */
  parts: AgentPart[];
  state: 'streaming' | 'done' | 'failed' | 'stopped';
  error?: string;
  turnId?: string;
  /** How many things the turn changed; 0 hides Undo. */
  changes: number;
  undone?: boolean;
}

const RECENT_DAYS = 30;
const PAGE = 10;

/**
 * The conversation with the agent and the recent threads to resume. Provided by Home,
 * since the prompt is always on the page.
 */
@Injectable()
export class AgentStore {
  private readonly threadsApi = inject(ThreadsApi);
  private readonly display = inject(DisplayStore);

  readonly messages = signal<AgentMessage[]>([]);
  readonly busy = computed(() => this.messages().at(-1)?.state === 'streaming');
  readonly title = signal('');
  /** Set once the thread exists; a first message is sent before it does. */
  private readonly threadId = signal<string | null>(null);
  /** In a conversation, rather than looking at the thread list. */
  readonly inThread = computed(() => this.threadId() !== null || this.messages().length > 0);

  /** Recent threads, most recent first. Null until loaded. */
  readonly threads = signal<Thread[] | null>(null);
  readonly moreThreads = signal(false);

  private nextId = 0;
  private turn?: Subscription;

  send(text: string): void {
    const message = text.trim();
    if (!message || this.busy()) return;
    if (!this.inThread()) this.title.set(message);
    const reply = this.nextId + 1;
    this.messages.update((list) => [
      ...list,
      {
        id: this.nextId++,
        role: 'user',
        parts: [{ kind: 'text', text: message }],
        state: 'done',
        changes: 0,
      },
      { id: this.nextId++, role: 'agent', parts: [], state: 'streaming', changes: 0 },
    ]);
    this.turn = this.thread()
      .pipe(switchMap((id) => this.threadsApi.turn(id, message)))
      .subscribe({
        next: (event) => this.apply(reply, event),
        error: (err: unknown) =>
          this.patch(reply, () => ({ state: 'failed', error: errorText(err) })),
        // A stream that ends without turn_finished.
        complete: () =>
          this.patch(reply, (m) => (m.state === 'streaming' ? { state: 'done' } : {})),
      });
  }

  stop(): void {
    const id = this.threadId();
    if (id && this.busy()) this.threadsApi.stop(id).subscribe();
  }

  undo(message: AgentMessage): void {
    const id = this.threadId();
    if (!id || !message.turnId) return;
    this.threadsApi.undo(id, message.turnId).subscribe(() => {
      this.patch(message.id, () => ({ undone: true }));
      this.display.refresh();
    });
  }

  /** Back to the thread list. A turn still running carries on in the background. */
  leave(): void {
    this.turn?.unsubscribe();
    this.threadId.set(null);
    this.title.set('');
    this.messages.set([]);
    this.loadThreads();
  }

  resume(thread: Thread): void {
    this.turn?.unsubscribe();
    this.threadId.set(thread.id);
    this.title.set(thread.title);
    this.messages.set([]);
    this.threadsApi.get(thread.id).subscribe((detail) => {
      if (this.threadId() === thread.id) this.messages.set(this.fromDetail(detail));
    });
  }

  loadThreads(): void {
    this.threadsApi.recent(RECENT_DAYS, PAGE + 1).subscribe((list) => {
      this.threads.set(list.slice(0, PAGE));
      this.moreThreads.set(list.length > PAGE);
    });
  }

  loadMoreThreads(): void {
    const shown = this.threads() ?? [];
    this.threadsApi.recent(RECENT_DAYS, PAGE + 1, shown.length).subscribe((list) => {
      this.threads.set([...shown, ...list.slice(0, PAGE)]);
      this.moreThreads.set(list.length > PAGE);
    });
  }

  private thread(): Observable<string> {
    const id = this.threadId();
    if (id) return of(id);
    return this.threadsApi.create().pipe(
      map((t) => t.id),
      tap((created) => this.threadId.set(created)),
    );
  }

  /** Rebuilds the conversation from the thread's stored model items, a pair per turn. */
  private fromDetail(detail: ThreadDetail): AgentMessage[] {
    return detail.turns.flatMap((turn) => {
      const items = detail.items.filter((i) => i.turn_id === turn.id).map((i) => i.item);
      const userItem = items.find((i) => i['role'] === 'user');
      const answered = new Set(
        items.filter((i) => i['type'] === 'function_call_output').map((i) => i['call_id']),
      );
      const parts: AgentPart[] = [];
      for (const item of items) {
        if (item['type'] === 'function_call') {
          const callId = String(item['call_id']);
          parts.push({
            kind: 'tool',
            callId,
            name: String(item['name']),
            state: answered.has(callId) ? 'done' : 'failed',
          });
        } else if (item['role'] === 'assistant') {
          const text = messageText(item['content']);
          if (text) parts.push({ kind: 'text', text });
        }
      }
      const user: AgentMessage = {
        id: this.nextId++,
        role: 'user',
        parts: [{ kind: 'text', text: messageText(userItem?.['content']) }],
        state: 'done',
        changes: 0,
      };
      const reply: AgentMessage = {
        id: this.nextId++,
        role: 'agent',
        parts,
        state:
          turn.status === 'failed' ? 'failed' : turn.status === 'cancelled' ? 'stopped' : 'done',
        error: turn.status === 'failed' ? (turn.error ?? undefined) : undefined,
        turnId: turn.id,
        changes: turn.changes,
      };
      return [user, reply];
    });
  }

  private apply(id: number, event: AgentEvent): void {
    switch (event.type) {
      case 'turn_started':
        return this.patch(id, () => ({ turnId: event.turn_id }));
      case 'text':
        return this.patch(id, (m) => {
          const last = m.parts.at(-1);
          return last?.kind === 'text'
            ? { parts: [...m.parts.slice(0, -1), { ...last, text: last.text + event.delta }] }
            : { parts: [...m.parts, { kind: 'text', text: event.delta }] };
        });
      case 'tool_call':
        return this.patch(id, (m) => ({
          parts: [
            ...m.parts,
            { kind: 'tool', callId: event.call_id, name: event.name, state: 'running' },
          ],
        }));
      case 'tool_result':
        return this.patch(id, (m) => ({
          parts: m.parts.map((p) =>
            p.kind === 'tool' && p.callId === event.call_id
              ? { ...p, state: event.ok ? 'done' : 'failed' }
              : p,
          ),
        }));
      case 'turn_finished':
        if (event.changes.length) this.display.refresh();
        return this.patch(id, () => ({
          state:
            event.status === 'completed'
              ? 'done'
              : event.status === 'cancelled'
                ? 'stopped'
                : 'failed',
          error: event.status === 'failed' ? (event.error ?? undefined) : undefined,
          changes: event.changes.length,
        }));
    }
  }

  private patch(id: number, change: (m: AgentMessage) => Partial<AgentMessage>): void {
    this.messages.update((list) => list.map((m) => (m.id === id ? { ...m, ...change(m) } : m)));
  }
}

/** A message item's content: a string, or parts with text. */
function messageText(content: unknown): string {
  if (typeof content === 'string') return content;
  if (!Array.isArray(content)) return '';
  return content
    .map((part) => (typeof part?.text === 'string' ? part.text : ''))
    .join('');
}

function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 0) return "Couldn't reach the dashboard. Is it running?";
    if (typeof err.detail === 'string') return err.detail;
  }
  return 'Something went wrong.';
}
