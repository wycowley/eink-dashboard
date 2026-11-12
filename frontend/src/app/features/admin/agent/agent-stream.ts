import { Injectable } from '@angular/core';

export interface AgentEvent {
  type: string;
  [key: string]: unknown;
}

/** Sends a message to the agent and reads the reply as server-sent events.
 *  Uses fetch because HttpClient can't stream a POST. Admin debug page only. */
@Injectable({ providedIn: 'root' })
export class AgentStream {
  async newThread(): Promise<string> {
    const res = await fetch('/api/threads', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    });
    return (await res.json()).id;
  }

  async send(threadId: string, message: string, onEvent: (e: AgentEvent) => void): Promise<void> {
    const res = await fetch(`/api/threads/${threadId}/turns`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message }),
    });
    if (!res.ok || !res.body) {
      throw new Error(`${res.status}: ${await res.text()}`);
    }
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += value;
      // Events are separated by a blank line.
      const parts = buffer.split('\n\n');
      buffer = parts.pop() ?? '';
      for (const part of parts) {
        const data = part.split('\n').find((line) => line.startsWith('data: '));
        if (data) onEvent(JSON.parse(data.slice(6)));
      }
    }
  }

  async stop(threadId: string): Promise<void> {
    await fetch(`/api/threads/${threadId}/stop`, { method: 'POST' });
  }
}
