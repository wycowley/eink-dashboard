import { Component, computed, inject, signal } from '@angular/core';
import { Automation, RunStatus } from '../../../core/models';
import { Badge, Tone } from '../../../shared/badge';
import { Clock } from '../../../shared/clock';
import { JsonView } from '../../../shared/json-view';
import { ago } from '../../../shared/relative-time';
import { AdminStore } from '../admin-store';
import { nextRun, pretty, scheduleText } from './format';

const RUN_TONE: Record<RunStatus, Tone> = { ok: 'ok', error: 'err', timeout: 'err' };

const NEW_AUTOMATION = {
  name: 'my automation',
  schedule: { kind: 'interval', every_seconds: 60 },
  steps: [
    { tool: 'weather', inputs: { location: 'Provo,US', units: 'imperial' }, output_key: 'weather.now' },
  ],
};

@Component({
  selector: 'app-automations-tab',
  imports: [Badge, JsonView],
  templateUrl: './automations-tab.html',
})
export class AutomationsTab {
  protected readonly store = inject(AdminStore);
  private readonly clock = inject(Clock);

  /** Display rows: each automation plus its formatted fields. Re-derives every clock tick. */
  protected readonly rows = computed(() => {
    const now = this.clock.now();
    return this.store.automations().map((automation) => ({
      automation,
      schedule: scheduleText(automation),
      lastRunAgo: ago(automation.last_run_at, now),
      lastRunTone: automation.last_run_status ? RUN_TONE[automation.last_run_status] : 'neutral',
      next: nextRun(automation, now),
    }));
  });

  protected readonly open = signal<string | null>(null);

  protected toggle(id: string): void {
    this.open.update((k) => (k === id ? null : id));
  }

  protected create(): void {
    this.store.prefill({ method: 'POST', path: '/automations', body: pretty(NEW_AUTOMATION) });
  }

  protected edit(a: Automation): void {
    const { name, description, schedule, steps, enabled } = a;
    this.store.prefill({
      method: 'PUT',
      path: `/automations/${a.id}`,
      body: pretty({ name, description, schedule, steps, enabled }),
    });
  }

  protected remove(a: Automation): void {
    this.store.prefill({ method: 'DELETE', path: `/automations/${a.id}`, body: '' });
  }
}
