import { Component, computed, inject, signal } from '@angular/core';
import { Automation } from '../../../core/models';
import { Clock } from '../../../shared/clock';
import { describeCron } from '../../../shared/format-cron';
import { humanize, since } from '../../../shared/relative-time';
import { AutomationsStore } from './automations-store';

function every(seconds: number): string {
  if (seconds % 86400 === 0)
    return seconds === 86400 ? 'Every day' : `Every ${seconds / 86400} days`;
  if (seconds % 3600 === 0)
    return seconds === 3600 ? 'Every hour' : `Every ${seconds / 3600} hours`;
  const minutes = Math.round(seconds / 60);
  return minutes === 1 ? 'Every minute' : `Every ${minutes} min`;
}

function scheduleText(a: Automation): string {
  switch (a.schedule.kind) {
    case 'interval':
      return every(a.schedule.every_seconds);
    case 'cron':
      return describeCron(a.schedule.expression);
    case 'on_change':
      return `When ${a.schedule.keys.join(' or ')} changes`;
    default:
      return 'Only when you run it';
  }
}

function statusOf(a: Automation, now: number): { text: string; tone: 'ok' | 'warn' | 'off' } {
  if (!a.enabled) return { text: 'Paused', tone: 'off' };
  if (a.status === 'blocked')
    return { text: 'Waiting on a connection that needs attention', tone: 'warn' };
  if (a.status === 'needs_approval')
    return { text: 'Waiting for your approval. Ask the agent to show it', tone: 'warn' };
  if (!a.last_run_at) return { text: 'Hasn’t run yet', tone: 'off' };
  const when = since(a.last_run_at, now);
  if (a.last_run_status === 'ok') return { text: `Worked ${when}`, tone: 'ok' };
  if (a.last_run_status === 'timeout') return { text: `Took too long ${when}`, tone: 'warn' };
  return { text: `Failed ${when}`, tone: 'warn' };
}

/** What runs on its own: when, whether it last worked, and a way to run, pause or remove it. */
@Component({
  selector: 'app-automations-panel',
  providers: [AutomationsStore],
  templateUrl: './automations-panel.html',
  styleUrls: ['../panel.css', './automations-panel.css'],
})
export class AutomationsPanel {
  protected readonly store = inject(AutomationsStore);
  private readonly clock = inject(Clock);

  protected readonly open = signal<string | null>(null);
  protected readonly confirming = signal<string | null>(null);

  protected readonly rows = computed(() => {
    const list = this.store.automations();
    if (!list) return null;
    const now = this.clock.now();
    return list.map((a) => ({
      automation: a,
      schedule: scheduleText(a),
      status: statusOf(a, now),
      tool: humanize(a.tool),
      inputs: Object.keys(a.inputs).length ? JSON.stringify(a.inputs, null, 2) : null,
      running: this.store.running().has(a.id),
      open: this.open() === a.id,
      confirming: this.confirming() === a.id,
      error: this.store.errors()[a.id] ?? (a.last_run_status !== 'ok' ? a.last_error : null),
    }));
  });

  protected toggle(id: string): void {
    this.open.set(this.open() === id ? null : id);
  }
}
