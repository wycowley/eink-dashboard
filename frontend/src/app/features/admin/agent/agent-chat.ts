import { Component, inject, signal } from '@angular/core';
import { AdminStore } from '../admin-store';
import { AgentEvent, AgentStream } from './agent-stream';

const MAX_RESULT_CHARS = 600;

/** Bare-bones agent chat for testing: one text box, one raw log of the stream. */
@Component({
  selector: 'app-agent-chat',
  template: `
    <section class="panel">
      <div class="panel-head">
        <h2>Agent</h2>
        <span class="muted small">{{ threadId() ? 'thread ' + threadId() : 'new thread' }}</span>
        <span class="spacer"></span>
        <button class="btn" type="button" (click)="reset()" [disabled]="running()">New thread</button>
      </div>
      <form class="agent" (submit)="$event.preventDefault(); send()" (keydown.meta.enter)="send()" (keydown.control.enter)="send()">
        <textarea class="input" aria-label="Message" placeholder="Ask the agent… (⌘↵ to send)"
          [value]="message()" (input)="message.set($any($event.target).value)"></textarea>
        <div class="agent-buttons">
          <button class="btn primary" type="submit" [disabled]="running() || !message().trim()">
            {{ running() ? 'Running…' : 'Send' }}
          </button>
          @if (running()) {
            <button class="btn" type="button" (click)="stop()">Stop</button>
          }
        </div>
        <pre class="agent-log">{{ log() || 'Nothing yet.' }}</pre>
      </form>
    </section>
  `,
  styles: `
    .agent { display: flex; flex-direction: column; gap: 8px; padding: 12px; }
    .agent textarea { min-height: 64px; }
    .agent-buttons { display: flex; gap: 8px; }
    .agent-log {
      margin: 0; padding: 10px; max-height: 480px; overflow: auto;
      white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px;
      border: 1px solid var(--border, #8884); border-radius: 6px;
    }
  `,
})
export class AgentChat {
  private readonly stream = inject(AgentStream);
  private readonly store = inject(AdminStore);

  protected readonly message = signal('');
  protected readonly log = signal('');
  protected readonly running = signal(false);
  protected readonly threadId = signal<string | null>(null);

  protected reset(): void {
    this.threadId.set(null);
    this.log.set('');
  }

  protected async send(): Promise<void> {
    const message = this.message().trim();
    if (!message || this.running()) return;
    this.running.set(true);
    this.message.set('');
    this.append(`\n\n> ${message}\n\n`);
    try {
      const threadId = this.threadId() ?? (await this.stream.newThread());
      this.threadId.set(threadId);
      await this.stream.send(threadId, message, (event) => this.show(event));
    } catch (e) {
      this.append(`\n[error] ${(e as Error).message}\n`);
    } finally {
      this.running.set(false);
      this.store.load();
    }
  }

  protected stop(): void {
    const threadId = this.threadId();
    if (threadId) void this.stream.stop(threadId);
  }

  private show(event: AgentEvent): void {
    switch (event.type) {
      case 'text':
        this.append(String(event['delta']));
        break;
      case 'tool_call':
        this.append(`\n[call] ${event['name']} ${event['arguments']}\n`);
        break;
      case 'tool_result': {
        const output = String(event['output']);
        const shown = output.length > MAX_RESULT_CHARS ? output.slice(0, MAX_RESULT_CHARS) + '…' : output;
        this.append(`[${event['ok'] ? 'ok' : 'failed'}] ${shown}\n\n`);
        break;
      }
      case 'turn_finished': {
        const changes = (event['changes'] as { kind: string; entity: string }[]) ?? [];
        this.append(
          `\n\n[${event['status']}${event['error'] ? ': ' + event['error'] : ''}] ` +
            `usage ${JSON.stringify(event['usage'])}` +
            (changes.length ? `\nchanges: ${changes.map((c) => `${c.kind} ${c.entity}`).join(', ')}` : '') +
            '\n',
        );
        break;
      }
    }
  }

  private append(text: string): void {
    this.log.update((log) => (log + text).trimStart());
  }
}
