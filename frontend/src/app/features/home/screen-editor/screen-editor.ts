import {
  Component,
  DestroyRef,
  ElementRef,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { Placement, PlacementUpdate, StateCondition } from '../../../core/models';
import { WidgetFrame } from '../../../shared/widget-frame/widget-frame';
import { DisplayStore } from '../display-store';
import { Box, GRID, LayoutStore, PANEL_H, PANEL_W, clampBox, snap } from './layout-store';

const MIN_SIZE = 20;

/** Which edges a handle drags; 'move' drags the whole box. */
type Grip = 'move' | 'n' | 's' | 'e' | 'w' | 'ne' | 'nw' | 'se' | 'sw';
const HANDLES: Exclude<Grip, 'move'>[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'];

interface Drag {
  id: string;
  grip: Grip;
  pointerX: number;
  pointerY: number;
  start: Box;
}

const OP_TEXT: Record<StateCondition['op'], string> = {
  exists: 'has a value',
  truthy: 'is on',
  eq: 'is',
  ne: 'is not',
  gt: 'is above',
  lt: 'is below',
  within: 'is within the last',
  older_than: 'is older than',
};

function conditionText(when: StateCondition): string {
  const value = when.op === 'exists' || when.op === 'truthy' ? '' : ` ${String(when.value)}`;
  const target = when.path ? `${when.key}.${when.path}` : when.key;
  return `Only shown when ${target} ${OP_TEXT[when.op]}${value}`;
}

/** Moves the edges `grip` holds by (dx, dy) panel pixels, keeping the box on the panel. */
function resize(start: Box, grip: Grip, dx: number, dy: number, grid: number): Box {
  if (grip === 'move') {
    return clampBox({ ...start, x: snap(start.x + dx, grid), y: snap(start.y + dy, grid) });
  }
  let { x, y, w, h } = start;
  const right = x + w;
  const bottom = y + h;
  if (grip.includes('e')) w = Math.max(Math.min(snap(right + dx, grid), PANEL_W) - x, MIN_SIZE);
  if (grip.includes('s')) h = Math.max(Math.min(snap(bottom + dy, grid), PANEL_H) - y, MIN_SIZE);
  if (grip.includes('w')) {
    x = Math.min(Math.max(snap(x + dx, grid), 0), right - MIN_SIZE);
    w = right - x;
  }
  if (grip.includes('n')) {
    y = Math.min(Math.max(snap(y + dy, grid), 0), bottom - MIN_SIZE);
    h = bottom - y;
  }
  return { x, y, w, h };
}

/**
 * The screen being edited at panel size: drag a box to move it, a handle to resize it, or a
 * widget from the catalog to add it. Boxes snap to the grid; hold Alt to place them freely.
 */
@Component({
  selector: 'app-screen-editor',
  imports: [WidgetFrame],
  templateUrl: './screen-editor.html',
  styleUrl: './screen-editor.css',
})
export class ScreenEditor {
  protected readonly layout = inject(LayoutStore);
  protected readonly display = inject(DisplayStore);
  protected readonly handles = HANDLES;

  private readonly canvas = viewChild.required<ElementRef<HTMLElement>>('canvas');
  protected readonly scale = signal(1);
  private readonly drag = signal<Drag | null>(null);
  /** Where a moved or resized box is until it's dropped. */
  private readonly draft = signal<{ id: string; box: Box } | null>(null);
  /** Where a widget dragged from the catalog would land. */
  protected readonly ghost = signal<Box | null>(null);

  protected readonly boxes = computed(() => {
    const screen = this.layout.screen();
    if (!screen) return [];
    const draft = this.draft();
    const widgets = this.layout.widgetsById();
    return screen.placements.map((p) => {
      const box: Box = draft?.id === p.id ? draft.box : p;
      return {
        placement: p,
        box,
        atTop: box.y < 24,
        name: widgets.get(p.widget_id)?.name ?? 'Widget',
        conditional: !!p.when,
        selected: p.id === this.layout.selectedId(),
      };
    });
  });

  protected readonly selection = computed(() => {
    const p = this.layout.selected();
    if (!p) return null;
    const draft = this.draft();
    const box = draft?.id === p.id ? draft.box : p;
    return {
      id: p.id,
      name: this.layout.widgetsById().get(p.widget_id)?.name ?? 'Widget',
      size: `${box.w} × ${box.h}`,
      position: `at ${box.x}, ${box.y}`,
      condition: p.when ? conditionText(p.when) : null,
    };
  });

  protected readonly dragging = computed(() => !!this.drag() || !!this.ghost());

  constructor() {
    const host = inject(ElementRef).nativeElement as HTMLElement;
    const observer = new ResizeObserver(() => {
      const wrap = host.querySelector('.wrap');
      if (wrap) this.scale.set(wrap.clientWidth / PANEL_W);
    });
    observer.observe(host);
    inject(DestroyRef).onDestroy(() => observer.disconnect());
  }

  protected rename(field: HTMLInputElement): void {
    if (!field.value.trim()) field.value = this.layout.screen()?.name ?? '';
    else this.layout.rename(field.value);
  }

  // --- moving and resizing ---------------------------------------------------

  protected grab(event: PointerEvent, placement: Placement, grip: Grip): void {
    if (event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    this.layout.selectedId.set(placement.id);
    this.canvas().nativeElement.focus({ preventScroll: true });
    const { x, y, w, h } = placement;
    this.drag.set({
      id: placement.id,
      grip,
      pointerX: event.clientX,
      pointerY: event.clientY,
      start: { x, y, w, h },
    });
    this.layout.busy.set(true);
  }

  protected pointerMove(event: PointerEvent): void {
    const drag = this.drag();
    if (!drag) return;
    const dx = (event.clientX - drag.pointerX) / this.scale();
    const dy = (event.clientY - drag.pointerY) / this.scale();
    const box = resize(drag.start, drag.grip, dx, dy, event.altKey ? 1 : GRID);
    this.draft.set({ id: drag.id, box });
  }

  protected pointerUp(): void {
    const drag = this.drag();
    const draft = this.draft();
    this.drag.set(null);
    this.draft.set(null);
    this.layout.busy.set(false);
    if (!drag || !draft) return;
    const changes: PlacementUpdate = {};
    for (const key of ['x', 'y', 'w', 'h'] as const) {
      if (draft.box[key] !== drag.start[key]) changes[key] = draft.box[key];
    }
    if (Object.keys(changes).length) this.layout.update(drag.id, changes);
  }

  protected keydown(event: KeyboardEvent): void {
    const p = this.layout.selected();
    if (!p) return;
    const step = event.altKey ? 1 : GRID;
    const moves: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0],
      ArrowRight: [step, 0],
      ArrowUp: [0, -step],
      ArrowDown: [0, step],
    };
    if (event.key in moves) {
      event.preventDefault();
      const [dx, dy] = moves[event.key];
      const box = event.shiftKey
        ? resize(p, 'se', dx, dy, 1)
        : clampBox({ x: p.x + dx, y: p.y + dy, w: p.w, h: p.h });
      this.layout.update(p.id, { x: box.x, y: box.y, w: box.w, h: box.h });
    } else if (event.key === 'Delete' || event.key === 'Backspace') {
      event.preventDefault();
      this.layout.remove(p.id);
    } else if (event.key === 'Escape') {
      event.stopPropagation();
      this.layout.selectedId.set(null);
    }
  }

  // --- dropping from the catalog ---------------------------------------------

  protected dragOver(event: DragEvent): void {
    const widget = this.layout.dragged();
    if (!widget) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy';
    const rect = this.canvas().nativeElement.getBoundingClientRect();
    const x = (event.clientX - rect.left) / this.scale() - widget.default_w / 2;
    const y = (event.clientY - rect.top) / this.scale() - widget.default_h / 2;
    this.ghost.set(clampBox({ x: snap(x), y: snap(y), w: widget.default_w, h: widget.default_h }));
  }

  protected dragLeave(event: DragEvent): void {
    if (!this.canvas().nativeElement.contains(event.relatedTarget as Node | null))
      this.ghost.set(null);
  }

  protected dropped(event: DragEvent): void {
    const widget = this.layout.dragged();
    const ghost = this.ghost();
    this.ghost.set(null);
    if (!widget || !ghost) return;
    event.preventDefault();
    this.layout.dragged.set(null);
    this.layout.add(widget, { x: ghost.x, y: ghost.y });
  }
}
