import { Injectable, inject } from '@angular/core';
import { ApiClient } from '../api/api-client';
import { AgentEvent, Thread, ThreadDetail, UndoResult } from '../models';

@Injectable({ providedIn: 'root' })
export class ThreadsApi {
  private readonly api = inject(ApiClient);

  /** Threads with a message, active in the last `days`, most recent first. */
  recent(days: number, limit: number, offset = 0) {
    return this.api.get<Thread[]>('/threads', { days, limit, offset });
  }

  get(threadId: string) {
    return this.api.get<ThreadDetail>(`/threads/${threadId}`);
  }

  create() {
    return this.api.post<Thread>('/threads', {});
  }

  /** Sends a message; emits the turn's events until it ends. Sign-ins come back to this page's address. */
  turn(threadId: string, message: string) {
    return this.api.stream<AgentEvent>(`/threads/${threadId}/turns`, {
      message,
      origin: window.location.origin,
    });
  }

  stop(threadId: string) {
    return this.api.post<void>(`/threads/${threadId}/stop`);
  }

  /** Answers a card: approves it, or stores the secret it asked for (no value only approves new hosts). */
  answerRequest(threadId: string, requestId: string, value: string | null = null) {
    return this.api.post<void>(`/threads/${threadId}/requests/${requestId}`, { value });
  }

  /** Declines an approval, or skips a secret. */
  cancelRequest(threadId: string, requestId: string) {
    return this.api.post<void>(`/threads/${threadId}/requests/${requestId}/cancel`);
  }

  undo(threadId: string, turnId: string) {
    return this.api.post<UndoResult>(`/threads/${threadId}/turns/${turnId}/undo`);
  }
}
