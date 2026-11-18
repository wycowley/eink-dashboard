import {
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { ScreenPreview } from '../../shared/screen-preview/screen-preview';
import { AgentPanel } from './agent-panel/agent-panel';
import { AgentStore } from './agent-panel/agent-store';
import { ConnectionsPanel } from './connections-panel/connections-panel';
import { DisplayStore } from './display-store';
import { NavSection, Navbar } from './navbar/navbar';
import { ScreensPanel } from './screens-panel/screens-panel';

/** Sections that have a panel so far. */
const PANELS = new Set<NavSection>(['agent', 'screens', 'connections']);

/** Layout shell: the navbar, the open section's panel, the preview and the prompt. */
@Component({
  selector: 'app-home',
  imports: [ScreenPreview, Navbar, ScreensPanel, AgentPanel, ConnectionsPanel],
  providers: [DisplayStore, AgentStore],
  host: {
    '[class.panel-open]': 'section() !== null',
    '[class.agent-open]': "section() === 'agent'",
    '[style.--prompt-top.px]': 'promptSlot()?.top',
    '[style.--prompt-height.px]': 'promptSlot()?.height',
    '(window:resize)': 'measureSlot()',
  },
  templateUrl: './home.html',
  styleUrl: './home.css',
})
export class Home {
  protected readonly display = inject(DisplayStore);
  protected readonly agent = inject(AgentStore);
  private readonly injector = inject(Injector);

  protected readonly section = signal<NavSection | null>(null);

  private readonly prompt = viewChild<ElementRef<HTMLInputElement>>('prompt');
  private readonly preview = viewChild('preview', { read: ElementRef<HTMLElement> });
  private readonly slot = viewChild<ElementRef<HTMLElement>>('slot');

  /** Where the prompt sat under the preview; in agent mode it stays at that height. */
  protected readonly promptSlot = signal<{ top: number; height: number } | null>(null);

  protected readonly dots = computed(() =>
    (this.display.status()?.screens ?? []).map((s) => ({
      ...s,
      active: s.id === this.display.activeId(),
    })),
  );

  protected openSection(section: NavSection): void {
    this.setSection(section !== this.section() && PANELS.has(section) ? section : null);
  }

  protected submit(): void {
    const input = this.prompt()?.nativeElement;
    if (!input?.value.trim() || this.agent.busy()) return;
    this.setSection('agent');
    this.agent.send(input.value);
    input.value = '';
  }

  protected setSection(section: NavSection | null): void {
    const moves = (section === 'agent') !== (this.section() === 'agent');
    if (!moves) return this.section.set(section);
    const prompt = this.prompt()?.nativeElement.getBoundingClientRect();
    if (section === 'agent' && prompt) this.promptSlot.set({ top: prompt.top, height: prompt.height });
    this.glide(() => this.section.set(section));
  }

  /** The empty slot left in the stage moves when the window resizes; the prompt follows. */
  protected measureSlot(): void {
    const slot = this.slot()?.nativeElement.getBoundingClientRect();
    if (slot) this.promptSlot.set({ top: slot.top, height: slot.height });
  }

  /** Animates the prompt and preview from where they were to where `change` puts them. */
  private glide(change: () => void): void {
    const elements = [this.prompt()?.nativeElement, this.preview()?.nativeElement].filter(
      (el): el is HTMLElement => !!el,
    );
    const before = elements.map((el) => el.getBoundingClientRect());
    change();
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    afterNextRender(
      () =>
        elements.forEach((el, i) => {
          const from = before[i];
          const to = el.getBoundingClientRect();
          const width = el === this.prompt()?.nativeElement;
          el.animate(
            [
              {
                transform: `translate(${from.left - to.left}px, ${from.top - to.top}px)`,
                ...(width && { width: `${from.width}px` }),
              },
              { transform: 'none', ...(width && { width: `${to.width}px` }) },
            ],
            { duration: 550, easing: 'cubic-bezier(0.2, 0.7, 0.2, 1)' },
          );
        }),
      { injector: this.injector },
    );
  }
}
