import { Component, inject } from '@angular/core';
import { SecretRequest } from '../../../core/models';
import { AgentPart, AgentStore, SECRET_TOOL, SecretState } from './agent-store';
import { MarkdownPipe } from './markdown';
import { SecretCard } from './secret-card';
import { NgTemplateOutlet } from '@angular/common';

/** Internal steps that mean nothing to the user. */
const QUIET_TOOLS = new Set(['load_skill', SECRET_TOOL]);

/** What the user sees for a step, when its name alone would be jargon. */
const TOOL_LABELS: Record<string, string> = {
  web_search: 'Searched the web',
  try_http_request: 'Tried the connection',
  list_integrations: 'Checked your connections',
};

/** The conversation, streamed straight onto the page. The prompt belongs to Home. */
@Component({
  selector: 'app-agent-panel',
  imports: [MarkdownPipe, NgTemplateOutlet, SecretCard],
  templateUrl: './agent-panel.html',
  styleUrl: './agent-panel.css',
})
export class AgentPanel {
  protected readonly store = inject(AgentStore);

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

  protected secretSummary(request: SecretRequest, state: SecretState): string {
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
  protected toolLabel(name: string): string {
    if (TOOL_LABELS[name]) return TOOL_LABELS[name];
    const words = name.replace(/[_-]+/g, ' ').trim();
    return words.charAt(0).toUpperCase() + words.slice(1);
  }
}
