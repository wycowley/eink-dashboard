import { Component, ViewEncapsulation, computed, inject, signal } from '@angular/core';
import { Clock } from '../../shared/clock';
import { ago } from '../../shared/relative-time';
import { AdminStore } from './admin-store';
import { AgentChat } from './agent/agent-chat';
import { RequestConsole } from './console/request-console';
import { ScreenPreview } from './screen-preview';
import { AutomationsTab } from './tabs/automations-tab';
import { ConnectionsTab } from './tabs/connections-tab';
import { NamespacesTab } from './tabs/namespaces-tab';
import { StateTab } from './tabs/state-tab';
import { ToolsTab } from './tabs/tools-tab';

type TabId = 'state' | 'automations' | 'tools' | 'connections' | 'namespaces';

@Component({
  selector: 'app-admin',
  imports: [
    AgentChat,
    ScreenPreview,
    RequestConsole,
    StateTab,
    AutomationsTab,
    ToolsTab,
    ConnectionsTab,
    NamespacesTab,
  ],
  providers: [AdminStore],
  templateUrl: './admin.html',
  styleUrls: ['./admin-theme.css', './admin.css'],
  // Unencapsulated so the theme reaches child tabs; every rule is scoped under app-admin.
  encapsulation: ViewEncapsulation.None,
})
export class Admin {
  protected readonly store = inject(AdminStore);
  private readonly clock = inject(Clock);

  protected readonly loadedAgo = computed(() => {
    const loaded = this.store.lastLoaded();
    return loaded ? ago(loaded, this.clock.now()) : null;
  });

  protected readonly tab = signal<TabId>('state');
  protected readonly tabs = computed(() => [
    { id: 'state' as const, label: 'State', count: this.store.state().length },
    { id: 'automations' as const, label: 'Automations', count: this.store.automations().length },
    { id: 'tools' as const, label: 'Tools', count: this.store.tools().length },
    { id: 'connections' as const, label: 'Connections', count: this.store.connections().length },
    { id: 'namespaces' as const, label: 'Namespaces', count: this.store.namespaces().length },
  ]);
}
