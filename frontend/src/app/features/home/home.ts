import { Component, computed, inject, signal } from '@angular/core';
import { ScreenPreview } from '../../shared/screen-preview/screen-preview';
import { DisplayStore } from './display-store';
import { NavSection, Navbar } from './navbar/navbar';
import { ScreensPanel } from './screens-panel/screens-panel';

/** Layout shell: the navbar, the open section's panel, the preview and the prompt. */
@Component({
  selector: 'app-home',
  imports: [ScreenPreview, Navbar, ScreensPanel],
  providers: [DisplayStore],
  host: { '[class.panel-open]': 'section() !== null' },
  templateUrl: './home.html',
  styleUrl: './home.css',
})
export class Home {
  protected readonly display = inject(DisplayStore);

  /** Only the Screens section has a panel so far. */
  protected readonly section = signal<NavSection | null>(null);

  protected readonly dots = computed(() =>
    (this.display.status()?.screens ?? []).map((s) => ({
      ...s,
      active: s.id === this.display.activeId(),
    })),
  );

  protected openSection(section: NavSection): void {
    this.section.set(section === 'screens' && this.section() !== 'screens' ? section : null);
  }
}
