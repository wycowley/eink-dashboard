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

  /** Sends a message; emits the turn's events until it ends. */
  turn(threadId: string, message: string) {
    return this.api.stream<AgentEvent>(`/threads/${threadId}/turns`, { message });
  }

  stop(threadId: string) {
    return this.api.post<void>(`/threads/${threadId}/stop`);
  }

  undo(threadId: string, turnId: string) {
    return this.api.post<UndoResult>(`/threads/${threadId}/turns/${turnId}/undo`);
  }
}
