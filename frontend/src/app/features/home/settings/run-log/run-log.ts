import { Component, computed, inject } from '@angular/core';
import { AutomationRun, RunTrigger } from '../../../../core/models';
import { compact, money } from '../format';
import { RunLogStore } from './run-log-store';

const TRIGGERS: Record<RunTrigger, string> = {
  schedule: 'On schedule',
  on_change: 'On change',
  manual: 'Run by hand',
};

type Tone = 'changed' | 'same' | 'failed';

/** Scrollable history of automation runs, grouped by hour. */
@Component({
  selector: 'app-run-log',
  providers: [RunLogStore],
  templateUrl: './run-log.html',
  styleUrls: ['../section.css', './run-log.css'],
})
export class RunLog {
  protected readonly store = inject(RunLogStore);

  protected readonly groups = computed(() => {
    const runs = this.store.runs();
    if (!runs) return null;
    const groups: { key: string; label: string; runs: ReturnType<typeof row>[] }[] = [];
    for (const run of runs) {
      const at = new Date(run.started_at);
      const key = `${at.toDateString()} ${at.getHours()}`;
      if (groups.at(-1)?.key !== key) groups.push({ key, label: hourLabel(at), runs: [] });
      groups.at(-1)!.runs.push(row(run, at));
    }
    return groups;
  });

  protected readonly emptyText = computed(() =>
    this.store.errorsOnly()
      ? 'No failed runs in the last week.'
      : 'No automation has run in the last week.',
  );

  protected onScroll(event: Event): void {
    const box = event.target as HTMLElement;
    if (box.scrollTop + box.clientHeight > box.scrollHeight - 240) this.store.loadMore();
  }

  protected setErrorsOnly(value: boolean): void {
    this.store.errorsOnly.set(value);
  }
}

function row(run: AutomationRun, at: Date) {
  const tone: Tone = run.status !== 'ok' ? 'failed' : run.changed ? 'changed' : 'same';
  const outcome =
    run.status === 'timeout'
      ? 'Timed out'
      : run.status === 'error'
        ? 'Failed'
        : run.changed
          ? 'Updated'
          : 'No change';
  const meta = [TRIGGERS[run.triggered_by], seconds(run.duration_ms)];
  if (run.tokens) meta.push(`${compact(run.tokens)} tokens · ${money(run.cost_usd ?? 0)}`);
  return {
    id: run.id,
    time: at.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', second: '2-digit' }),
    name: run.automation_name,
    tone,
    outcome,
    meta: meta.join(' · '),
    error: run.error,
  };
}

function seconds(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** "Today, 11 PM", "Yesterday, 9 AM", "Mon, Dec 1, 3 PM". */
function hourLabel(at: Date): string {
  const hour = at.toLocaleTimeString([], { hour: 'numeric' });
  const today = new Date();
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
  if (at.toDateString() === today.toDateString()) return `Today, ${hour}`;
  if (at.toDateString() === yesterday.toDateString()) return `Yesterday, ${hour}`;
  const day = at.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
  return `${day}, ${hour}`;
}
