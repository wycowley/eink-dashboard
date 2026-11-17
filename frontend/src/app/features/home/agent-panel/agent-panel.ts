import { Component, inject } from '@angular/core';
import { AgentPart, AgentStore } from './agent-store';
import { MarkdownPipe } from './markdown';
import { NgTemplateOutlet } from '@angular/common';

/** Internal steps that mean nothing to the user. */
const QUIET_TOOLS = new Set(['load_skill']);

/** The conversation, streamed straight onto the page. The prompt belongs to Home. */
@Component({
  selector: 'app-agent-panel',
  imports: [MarkdownPipe, NgTemplateOutlet],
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
    return parts.filter((p) => p.kind === 'text' || !QUIET_TOOLS.has(p.name));
  }

  /** `list_screens` → "List screens". */
  protected toolLabel(name: string): string {
    const words = name.replace(/[_-]+/g, ' ').trim();
    return words.charAt(0).toUpperCase() + words.slice(1);
  }
}
