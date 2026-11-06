import { Component, inject, signal } from '@angular/core';
import { JsonView } from '../../../shared/json-view';
import { AdminStore } from '../admin-store';

@Component({
  selector: 'app-namespaces-tab',
  imports: [JsonView],
  templateUrl: './namespaces-tab.html',
})
export class NamespacesTab {
  protected readonly store = inject(AdminStore);
  protected readonly open = signal<string | null>(null);

  protected toggle(id: string): void {
    this.open.update((k) => (k === id ? null : id));
  }

  protected toolNames(namespaceId: string): string {
    return this.store
      .tools()
      .filter((t) => t.namespace_id === namespaceId)
      .map((t) => t.name)
      .join(', ');
  }
}
