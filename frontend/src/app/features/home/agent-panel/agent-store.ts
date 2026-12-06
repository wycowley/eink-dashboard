import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, Subscription, filter, map, of, switchMap, take, tap, timer } from 'rxjs';
import { ApiError } from '../../../core/api/api-error';
import {
  AgentEvent,
  RequestResult,
  SecretRequest,
  Thread,
  ThreadDetail,
  UserRequest,
} from '../../../core/models';
import { ThreadsApi } from '../../../core/services';
import { DisplayStore } from '../display-store';

export type RequestState = 'pending' | 'sending' | RequestResult;

export type AgentPart =
  | { kind: 'text'; text: string }
  /** `args` is the call's JSON arguments; `output` what came back, once it has. */
  | {
      kind: 'tool';
      callId: string;
      name: string;
      args: string;
      output?: string;
      state: 'running' | 'done' | 'failed';
    }
  /** A card the turn waits on; a key `request` is partial when rebuilt from history. */
  | { kind: 'request'; request: UserRequest; state: RequestState; error?: string };

/** The agent tool behind a secret card. */
export const SECRET_TOOL = 'request_api_key';
const POLL_MS = 2000;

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

  /** How full the thread's context is, and where a new thread is suggested. */
  readonly contextTokens = signal(0);
  readonly contextNudge = signal(100_000);
  readonly suggestNewThread = computed(() => this.contextTokens() >= this.contextNudge());

  private nextId = 0;
  private turn?: Subscription;
  /** Follows a turn that was already running when its thread was opened. */
  private watching?: Subscription;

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

  /** Approves a card. For a key, sends it; `null` only approves new hosts for a stored one. */
  answerRequest(message: AgentMessage, request: UserRequest, value: string | null = null): void {
    const id = this.threadId();
    if (!id) return;
    this.patchRequest(message.id, request.id, { state: 'sending', error: undefined });
    this.threadsApi.answerRequest(id, request.id, value).subscribe({
      // A live stream also reports this; a resumed thread only learns it here.
      next: () =>
        this.patchRequest(message.id, request.id, {
          state: request.kind === 'secret' && value !== null ? 'saved' : 'approved',
        }),
      error: (err: unknown) =>
        this.patchRequest(message.id, request.id, { state: 'pending', error: errorText(err) }),
    });
  }

  /** Declines an approval, or skips a key. */
  cancelRequest(message: AgentMessage, request: UserRequest): void {
    const id = this.threadId();
    if (!id) return;
    this.patchRequest(message.id, request.id, { state: 'sending' });
    this.threadsApi.cancelRequest(id, request.id).subscribe({
      next: () =>
        this.patchRequest(message.id, request.id, {
          state: request.kind === 'approval' ? 'declined' : 'cancelled',
        }),
      error: (err: unknown) =>
        this.patchRequest(message.id, request.id, { state: 'pending', error: errorText(err) }),
    });
  }

  /** Back to the thread list. A turn still running carries on in the background. */
  leave(): void {
    this.turn?.unsubscribe();
    this.watching?.unsubscribe();
    this.threadId.set(null);
    this.title.set('');
    this.messages.set([]);
    this.contextTokens.set(0);
    this.loadThreads();
  }

  resume(thread: Thread): void {
    this.turn?.unsubscribe();
    this.watching?.unsubscribe();
    this.threadId.set(thread.id);
    this.title.set(thread.title);
    this.messages.set([]);
    this.contextTokens.set(0);
    this.threadsApi.get(thread.id).subscribe((detail) => {
      if (this.threadId() !== thread.id) return;
      this.messages.set(this.fromDetail(detail));
      this.setContext(detail);
      if (running(detail)) this.watch(thread.id);
    });
  }

  /** Polls a turn this page didn't start until it ends, then shows how it ended. */
  private watch(threadId: string): void {
    this.watching = timer(POLL_MS, POLL_MS)
      .pipe(
        switchMap(() => this.threadsApi.get(threadId)),
        filter((detail) => !running(detail)),
        take(1),
      )
      .subscribe((detail) => {
        if (this.threadId() !== threadId) return;
        this.messages.set(this.fromDetail(detail));
        this.setContext(detail);
        this.display.refresh();
      });
  }

  private setContext(detail: ThreadDetail): void {
    this.contextTokens.set(detail.context_tokens);
    this.contextNudge.set(detail.context_nudge_tokens);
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
      const outputs = new Map(
        items
          .filter((i) => i['type'] === 'function_call_output')
          .map((i) => [i['call_id'], String(i['output'])]),
      );
      const parts: AgentPart[] = [];
      for (const item of items) {
        const waiting =
          item['type'] === 'function_call' && !outputs.has(item['call_id']) ? detail.pending_request : null;
        if (waiting) {
          parts.push({ kind: 'request', request: waiting, state: 'pending' });
        } else if (item['type'] === 'function_call' && item['name'] === SECRET_TOOL) {
          const part = secretPart(item, outputs.get(item['call_id']));
          if (part) parts.push(part);
        } else if (item['type'] === 'web_search_call') {
          parts.push({
            kind: 'tool',
            callId: String(item['id']),
            name: 'web_search',
            args: webSearchArgs(item),
            output: '',
            state: item['status'] === 'failed' ? 'failed' : 'done',
          });
        } else if (item['type'] === 'function_call') {
          const callId = String(item['call_id']);
          parts.push({
            kind: 'tool',
            callId,
            name: String(item['name']),
            args: String(item['arguments'] ?? '{}'),
            output: outputs.get(callId),
            state: !outputs.has(callId)
              ? turn.status === 'running'
                ? 'running'
                : 'failed'
              : failedOutput(outputs.get(callId)!)
                ? 'failed'
                : 'done',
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
          turn.status === 'failed'
            ? 'failed'
            : turn.status === 'cancelled'
              ? 'stopped'
              : turn.status === 'running'
                ? 'streaming'
                : 'done',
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
            {
              kind: 'tool',
              callId: event.call_id,
              name: event.name,
              args: event.arguments,
              state: 'running',
            },
          ],
        }));
      case 'tool_result':
        return this.patch(id, (m) => ({
          parts: m.parts.map((p) =>
            p.kind === 'tool' && p.callId === event.call_id
              ? {
                  ...p,
                  args: event.arguments ?? p.args,
                  output: event.output,
                  state: event.ok ? 'done' : 'failed',
                }
              : p,
          ),
        }));
      case 'context':
        return this.contextTokens.set(event.tokens);
      case 'user_request':
        return this.patch(id, (m) => ({
          parts: [...m.parts, { kind: 'request', request: event.request, state: 'pending' }],
        }));
      case 'user_request_closed':
        return this.patchRequest(id, event.id, { state: event.result });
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

  private patchRequest(
    id: number,
    requestId: string,
    change: { state: RequestState; error?: string },
  ): void {
    this.patch(id, (m) => ({
      parts: m.parts.map((p) =>
        p.kind === 'request' && p.request.id === requestId ? { ...p, ...change } : p,
      ),
    }));
  }

  private patch(id: number, change: (m: AgentMessage) => Partial<AgentMessage>): void {
    this.messages.update((list) => list.map((m) => (m.id === id ? { ...m, ...change(m) } : m)));
  }
}

function running(detail: ThreadDetail): boolean {
  return detail.turns.at(-1)?.status === 'running';
}

/** The query of a hosted web search, when the provider reported it. */
function webSearchArgs(item: Record<string, unknown>): string {
  const action = item['action'] as { query?: unknown } | undefined;
  return typeof action?.query === 'string' ? JSON.stringify({ query: action.query }) : '{}';
}

/** Stored outputs don't keep `ok`; these are how failures read. */
function failedOutput(output: string): boolean {
  return /^(invalid arguments: |no tool named |[A-Z]\w*(Error|Exception): )/.test(output);
}

/** How a finished key request ended, from history. */
function secretPart(call: Record<string, unknown>, output: string | undefined): AgentPart | null {
  if (output === undefined) return null;
  let result: unknown;
  try {
    result = JSON.parse(output)?.result;
  } catch {
    return null;
  }
  if (result !== 'saved' && result !== 'approved' && result !== 'cancelled' && result !== 'timed_out') {
    return null;
  }
  let args: Partial<SecretRequest> = {};
  try {
    args = JSON.parse(String(call['arguments']));
  } catch {
    // Shown with what is known.
  }
  const request: SecretRequest = {
    kind: 'secret',
    id: String(call['call_id']),
    connection_id: '',
    service: args.service ?? 'Key',
    secret_name: args.secret_name ?? '',
    hosts: args.hosts ?? [],
    instructions: '',
    signup_url: null,
    has_value: false,
    replacing: false,
  };
  return { kind: 'request', request, state: result };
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
