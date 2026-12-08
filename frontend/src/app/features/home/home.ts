import {
  Component,
  DestroyRef,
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
import { AutomationsPanel } from './automations-panel/automations-panel';
import { ConnectionsPanel } from './connections-panel/connections-panel';
import { DisplayStore } from './display-store';
import { NavSection, Navbar } from './navbar/navbar';
import { LayoutStore, PANEL_W, clampBox, snap } from './screen-editor/layout-store';
import { ScreenEditor } from './screen-editor/screen-editor';
import { ScreensPanel } from './screens-panel/screens-panel';
import { Settings } from './settings/settings';
import { StatePanel } from './state-panel/state-panel';
import { ToolsPanel } from './tools-panel/tools-panel';
import { WidgetsPanel } from './widgets-panel/widgets-panel';

const WIDTH_KEY = 'panel-width';
const MIN_WIDTH = 260;
const MAX_WIDTH = 800;
/** Matches `.panel` left and `.resizer` offset in home.css. */
const PANEL_LEFT = 20;
const HANDLE_GAP = 4;
/** Matches the breakpoint in home.css. */
const MOBILE_QUERY = '(max-width: 720px)';

function loadWidth(): number | null {
  const saved = Number(localStorage.getItem(WIDTH_KEY));
  return saved > 0 ? saved : null;
}

function saveWidth(width: number | null): void {
  if (width === null) localStorage.removeItem(WIDTH_KEY);
  else localStorage.setItem(WIDTH_KEY, String(width));
}

/** Layout shell: the navbar, the open section's panel, the preview and the prompt. */
@Component({
  selector: 'app-home',
  imports: [
    ScreenPreview,
    Navbar,
    ScreensPanel,
    WidgetsPanel,
    StatePanel,
    AutomationsPanel,
    ToolsPanel,
    AgentPanel,
    ConnectionsPanel,
    ScreenEditor,
    Settings,
  ],
  providers: [DisplayStore, AgentStore, LayoutStore],
  host: {
    '[class.panel-open]': 'section() !== null',
    '[class.agent-open]': "section() === 'agent'",
    '[style.--prompt-top.px]': 'promptSlot()?.top',
    '[style.--prompt-height.px]': 'promptSlot()?.height',
    '[style.--prompt-extra.px]': 'promptExtra()',
    '[style.--panel-width.px]': 'panelWidth()',
    '[class.resizing]': 'drag() !== null',
    '[class.mobile]': 'mobile()',
    '(window:resize)': 'measureSlot()',
  },
  templateUrl: './home.html',
  styleUrl: './home.css',
})
export class Home {
  protected readonly display = inject(DisplayStore);
  protected readonly agent = inject(AgentStore);
  protected readonly layout = inject(LayoutStore);
  private readonly injector = inject(Injector);

  /** Phones show one thing at a time: a panel or the display, picked from the tab bar. */
  protected readonly mobile = signal(matchMedia(MOBILE_QUERY).matches);
  /** Phones open on the agent; the display is a tab away. */
  protected readonly section = signal<NavSection | null>(this.mobile() ? 'agent' : null);
  protected readonly settingsOpen = signal(false);
  /** A catalog widget is over the preview. */
  protected readonly dropping = signal(false);

  private readonly prompt = viewChild<ElementRef<HTMLTextAreaElement>>('prompt');
  private readonly preview = viewChild('preview', { read: ElementRef<HTMLElement> });
  private readonly slot = viewChild<ElementRef<HTMLElement>>('slot');

  /** Where the prompt sat under the preview; in agent mode it stays at that height. */
  protected readonly promptSlot = signal<{ top: number; height: number } | null>(null);
  /** How far the prompt has grown above its one-line height. */
  protected readonly promptExtra = signal(0);

  /** The width the user dragged the panels to; null keeps the CSS default. */
  protected readonly panelWidth = signal<number | null>(loadWidth());
  /** Where a resize drag started. */
  protected readonly drag = signal<{ x: number; width: number } | null>(null);

  protected readonly dots = computed(() =>
    (this.display.status()?.screens ?? []).map((s) => ({
      ...s,
      active: s.id === this.display.activeId(),
    })),
  );

  constructor() {
    const query = matchMedia(MOBILE_QUERY);
    const onChange = () => this.mobile.set(query.matches);
    query.addEventListener('change', onChange);
    inject(DestroyRef).onDestroy(() => query.removeEventListener('change', onChange));
  }

  protected openSection(section: NavSection | null): void {
    if (this.mobile()) return this.setSection(section);
    this.setSection(section !== this.section() ? section : null);
  }

  /** Opens the editor with the catalog beside it. */
  protected editScreen(screenId: string): void {
    this.layout.edit(screenId);
    this.setSection('widgets');
  }

  protected newScreen(): void {
    this.layout.create();
    this.setSection('widgets');
  }

  protected previewDragOver(event: DragEvent): void {
    if (!this.layout.dragged()) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
    this.dropping.set(true);
  }

  /** Adds the dragged widget where it was dropped, then opens the editor on it. */
  protected previewDrop(event: DragEvent): void {
    const widget = this.layout.dragged();
    const screenId = this.display.activeId();
    const el = this.preview()?.nativeElement;
    this.dropping.set(false);
    if (!widget || !screenId || !el) return;
    event.preventDefault();
    this.layout.dragged.set(null);
    const rect = el.getBoundingClientRect();
    const scale = rect.width / PANEL_W;
    const box = clampBox({
      x: snap((event.clientX - rect.left) / scale - widget.default_w / 2),
      y: snap((event.clientY - rect.top) / scale - widget.default_h / 2),
      w: widget.default_w,
      h: widget.default_h,
    });
    this.layout.edit(screenId, () => this.layout.add(widget, box));
    this.setSection('widgets');
  }

  protected submit(): void {
    const input = this.prompt()?.nativeElement;
    if (!input?.value.trim() || this.agent.busy()) return;
    this.setSection('agent');
    this.agent.send(input.value);
    input.value = '';
    this.fit();
  }

  protected onEnter(event: Event): void {
    if ((event as KeyboardEvent).shiftKey) return;
    event.preventDefault();
    this.submit();
  }

  /** Sizes the prompt to its text, up to three lines. */
  protected fit(): void {
    const input = this.prompt()?.nativeElement;
    if (!input) return;
    input.style.height = '';
    const base = input.offsetHeight;
    const style = getComputedStyle(input);
    const line = parseFloat(style.lineHeight);
    const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
    const max = line * 3 + padding;
    const height = Math.min(input.scrollHeight, max);
    input.style.height = `${height}px`;
    input.style.overflowY = input.scrollHeight > max ? 'auto' : 'hidden';
    this.promptExtra.set(height - base);
  }

  protected setSection(section: NavSection | null): void {
    const moves = (section === 'agent') !== (this.section() === 'agent');
    if (!moves || this.mobile()) return this.section.set(section);
    const prompt = this.prompt()?.nativeElement.getBoundingClientRect();
    if (section === 'agent' && prompt) {
      const extra = this.promptExtra();
      this.promptSlot.set({ top: prompt.top + extra, height: prompt.height - extra });
    }
    this.glide(() => this.section.set(section));
  }

  protected startResize(event: PointerEvent): void {
    if (event.button !== 0) return;
    event.preventDefault();
    const handle = event.currentTarget as HTMLElement;
    handle.setPointerCapture(event.pointerId);
    this.drag.set({ x: event.clientX, width: this.currentWidth(handle) });
  }

  protected resize(event: PointerEvent): void {
    const drag = this.drag();
    if (drag) this.setWidth(drag.width + event.clientX - drag.x);
  }

  protected endResize(): void {
    if (!this.drag()) return;
    this.drag.set(null);
    saveWidth(this.panelWidth());
  }

  protected resizeByKey(event: KeyboardEvent): void {
    const step = { ArrowLeft: -16, ArrowRight: 16 }[event.key];
    if (!step) return;
    event.preventDefault();
    this.setWidth(this.currentWidth(event.currentTarget as HTMLElement) + step);
    saveWidth(this.panelWidth());
  }

  protected resetWidth(): void {
    this.panelWidth.set(null);
    saveWidth(this.panelWidth());
    afterNextRender(() => this.measureSlot(), { injector: this.injector });
  }

  /** The handle sits just right of the panel. */
  private currentWidth(handle: HTMLElement): number {
    return handle.getBoundingClientRect().left - PANEL_LEFT - HANDLE_GAP;
  }

  private setWidth(width: number): void {
    const max = Math.max(MIN_WIDTH, Math.min(MAX_WIDTH, innerWidth - 360));
    const clamped = Math.round(Math.min(max, Math.max(MIN_WIDTH, width)));
    this.panelWidth.set(clamped);
    afterNextRender(() => this.measureSlot(), { injector: this.injector });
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
