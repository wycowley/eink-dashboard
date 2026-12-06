import { Component, input, output, signal } from '@angular/core';

export type NavSection =
  'agent' | 'screens' | 'widgets' | 'state' | 'automations' | 'tools' | 'connections';

interface NavItem {
  key: NavSection;
  label: string;
  /** SVG path data on a 24x24 grid, stroked. */
  icon: string;
}

const ITEMS: NavItem[] = [
  {
    key: 'agent',
    label: 'Agent',
    icon: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z M18.5 15l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z',
  },
  { key: 'screens', label: 'Screens', icon: 'M3 5h18v12H3z M8 21h8 M12 17v4' },
  {
    key: 'widgets',
    label: 'Widgets',
    icon: 'M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z',
  },
  {
    key: 'state',
    label: 'State',
    icon: 'M4 6c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6 M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3',
  },
  {
    key: 'automations',
    label: 'Automations',
    icon: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z M12 7v5l3 2',
  },
  {
    key: 'tools',
    label: 'Tools',
    icon: 'M14.7 6.3a4 4 0 0 0-5.4 5.4L3.6 17.4a1.4 1.4 0 0 0 2 2l5.7-5.7a4 4 0 0 0 5.4-5.4l-2.4 2.4-2.1-.4-.4-2.1z',
  },
  {
    key: 'connections',
    label: 'Connections',
    icon: 'M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1 M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1',
  },
];

/** The menu button; opening it brings the sections in one by one. */
@Component({
  selector: 'app-navbar',
  host: { '(document:keydown.escape)': 'close()' },
  templateUrl: './navbar.html',
  styleUrl: './navbar.css',
})
export class Navbar {
  protected readonly items = ITEMS;
  protected readonly open = signal(false);
  protected readonly hasOpened = signal(false);
  /** The section currently shown, highlighted in the menu. */
  readonly active = input<NavSection | null>(null);
  readonly select = output<NavSection>();
  readonly closed = output<void>();

  protected toggle(): void {
    if (this.open()) {
      this.close();
    } else {
      this.hasOpened.set(true);
      this.open.set(true);
    }
  }

  protected close(): void {
    if (!this.open()) return;
    this.open.set(false);
    this.closed.emit();
  }
}
