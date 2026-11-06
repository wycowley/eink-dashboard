import { Component, inject, signal } from '@angular/core';
import { Tool } from '../../../core/models';
import { Badge } from '../../../shared/badge';
import { JsonView } from '../../../shared/json-view';
import { AdminStore } from '../admin-store';
import { exampleInputs, pretty } from './format';

@Component({
  selector: 'app-tools-tab',
  imports: [Badge, JsonView],
  templateUrl: './tools-tab.html',
})
export class ToolsTab {
  protected readonly store = inject(AdminStore);
  protected readonly open = signal<string | null>(null);

  protected toggle(id: string): void {
    this.open.update((k) => (k === id ? null : id));
  }

  protected connectionName(id: string | null): string | null {
    if (!id) return null;
    return this.store.connections().find((c) => c.id === id)?.display_name ?? id;
  }

  protected test(t: Tool): void {
    this.store.prefill({
      method: 'POST',
      path: `/tools/${t.id}/test`,
      body: pretty({ inputs: exampleInputs(t.input_schema) }),
    });
  }

  protected link(t: Tool): void {
    this.store.prefill({
      method: 'PUT',
      path: `/tools/${t.id}/connection`,
      body: pretty({ connection_id: this.store.connections()[0]?.id ?? null }),
    });
  }
}
