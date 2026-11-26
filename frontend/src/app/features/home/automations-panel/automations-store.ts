import { Injectable, effect, inject, signal } from '@angular/core';
import { ApiError } from '../../../core/api/api-error';
import { Automation, AutomationCreate } from '../../../core/models';
import { AutomationsApi } from '../../../core/services';
import { DisplayStore } from '../display-store';

/** All automations. Provided by AutomationsPanel. */
@Injectable()
export class AutomationsStore {
  private readonly automationsApi = inject(AutomationsApi);
  private readonly display = inject(DisplayStore);

  /** Null until loaded. */
  readonly automations = signal<Automation[] | null>(null);
  /** Ids running right now from the panel. */
  readonly running = signal<ReadonlySet<string>>(new Set());
  /** The last failed action, by automation id. */
  readonly errors = signal<Record<string, string>>({});

  constructor() {
    effect(() => {
      this.display.version();
      this.load();
    });
  }

  load(): void {
    this.automationsApi
      .list()
      .subscribe((list) =>
        this.automations.set([...list].sort((a, b) => a.name.localeCompare(b.name))),
      );
  }

  run(automation: Automation): void {
    this.mark(automation.id, true);
    this.clearError(automation.id);
    this.automationsApi.run(automation.id).subscribe({
      next: (updated) => {
        this.mark(automation.id, false);
        this.replace(updated);
        this.display.refresh();
      },
      error: (err: unknown) => {
        this.mark(automation.id, false);
        this.fail(automation.id, err);
      },
    });
  }

  setEnabled(automation: Automation, enabled: boolean): void {
    this.replace({ ...automation, enabled });
    const data: AutomationCreate = {
      name: automation.name,
      description: automation.description,
      schedule: automation.schedule,
      tool: automation.tool,
      inputs: automation.inputs,
      output_key: automation.output_key,
      enabled,
    };
    this.automationsApi.update(automation.id, data).subscribe({
      next: (updated) => this.replace(updated),
      error: (err: unknown) => {
        this.replace(automation);
        this.fail(automation.id, err);
      },
    });
  }

  remove(automation: Automation): void {
    this.automations.update((list) => list?.filter((a) => a.id !== automation.id) ?? null);
    this.automationsApi.delete(automation.id).subscribe({ error: () => this.load() });
  }

  private replace(automation: Automation): void {
    this.automations.update(
      (list) => list?.map((a) => (a.id === automation.id ? automation : a)) ?? null,
    );
  }

  private mark(id: string, running: boolean): void {
    this.running.update((ids) => {
      const next = new Set(ids);
      if (running) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  private fail(id: string, err: unknown): void {
    const text =
      err instanceof ApiError && typeof err.detail === 'string' ? err.detail : 'That didn’t work.';
    this.errors.update((all) => ({ ...all, [id]: text }));
  }

  private clearError(id: string): void {
    this.errors.update(({ [id]: _, ...rest }) => rest);
  }
}
