import { Component, inject, signal } from '@angular/core';
import { UserRequest } from '../../../core/models';
import { AgentMessage, AgentPart, AgentStore, RequestState, SECRET_TOOL } from './agent-store';
import { ApprovalCard } from './approval-card';
import { ContextMeter } from './context-meter';
import { SignInCard } from './sign-in-card';
import { MarkdownPipe } from './markdown';
import { SecretCard } from './secret-card';
import { ToolDetails } from './tool-details';
import { NgTemplateOutlet } from '@angular/common';

/** Steps drawn their own way. */
const QUIET_TOOLS = new Set([SECRET_TOOL]);

/** What the user sees for a step, when its name alone would be jargon. */
const TOOL_LABELS: Record<string, string> = {
  web_search: 'Searched the web',
  // Only in older chats.
  try_http_request: 'Tried the connection',
  test_code: 'Tested the code',
  create_code_tool: 'Saved the tool',
  list_integrations: 'Checked your connections',
  connect_mcp_server: 'Connected the service',
};

/** The conversation, streamed straight onto the page. The prompt belongs to Home. */
@Component({
  selector: 'app-agent-panel',
  imports: [ApprovalCard, ContextMeter, MarkdownPipe, NgTemplateOutlet, SecretCard, SignInCard, ToolDetails],
  templateUrl: './agent-panel.html',
  styleUrl: './agent-panel.css',
})
export class AgentPanel {
  protected readonly store = inject(AgentStore);

  /** Steps whose details are open, by message and call id. */
  private readonly open = signal(new Set<string>());


  protected isOpen(message: AgentMessage, part: AgentPart & { kind: 'tool' }): boolean {
    return this.open().has(`${message.id}:${part.callId}`);
  }

  protected toggle(message: AgentMessage, part: AgentPart & { kind: 'tool' }): void {
    const key = `${message.id}:${part.callId}`;
    this.open.update((open) => {
      const next = new Set(open);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  }

  constructor() {
    if (!this.store.inThread()) this.store.loadThreads();
  }

  /** "Just now", "3h ago", "Yesterday", "Mon", "Oct 12". */
  protected when(iso: string): string {
    const then = new Date(iso);
    const minutes = (Date.now() - then.getTime()) / 60_000;
    if (minutes < 1) return 'Just now';
    if (minutes < 60) return `${Math.floor(minutes)}m ago`;
    if (minutes < 60 * 24) return `${Math.floor(minutes / 60)}h ago`;
    if (minutes < 60 * 48) return 'Yesterday';
    if (minutes < 60 * 24 * 7) return then.toLocaleDateString(undefined, { weekday: 'short' });
    return then.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  protected visible(parts: AgentPart[]): AgentPart[] {
    return parts.filter((p) => p.kind !== 'tool' || !QUIET_TOOLS.has(p.name));
  }

  /** One line for a card that is no longer waiting. */
  protected requestSummary(request: UserRequest, state: RequestState): string {
    if (request.kind === 'approval') {
      const what = request.title.replace(/\?$/, '');
      if (state === 'approved') return `Approved: ${what}`;
      if (state === 'declined') return `Declined: ${what}`;
      return `No answer: ${what}`;
    }
    if (request.kind === 'sign_in') {
      if (state === 'approved') return `Signed in to ${request.service}`;
      if (state === 'declined') return `${request.service} sign-in was refused`;
      if (state === 'cancelled') return `Skipped signing in to ${request.service}`;
      return `${request.service} sign-in expired`;
    }
    switch (state) {
      case 'saved':
        return `${request.service} key saved`;
      case 'approved':
        return `${request.service} key allowed for ${request.hosts.join(', ')}`;
      case 'cancelled':
        return `${request.service} key not added`;
      default:
        return `${request.service} key request expired`;
    }
  }

  /** `list_screens` → "List screens". */
  protected toolLabel(part: Extract<AgentPart, { kind: 'tool' }>): string {
    const name = part.name;
    if (name === 'load_skill') {
      const skill = argument(part.args, 'name');
      return skill ? `Loaded the ${skill} skill` : 'Loaded a skill';
    }
    if (TOOL_LABELS[name]) return TOOL_LABELS[name];
    const words = name.replace(/[_-]+/g, ' ').trim();
    return words.charAt(0).toUpperCase() + words.slice(1);
  }
}

function argument(args: string, key: string): string | undefined {
  try {
    const value = JSON.parse(args)?.[key];
    return typeof value === 'string' ? value : undefined;
  } catch {
    return undefined;
  }
}
