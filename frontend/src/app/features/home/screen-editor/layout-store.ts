import { Injectable, computed, effect, inject, signal, untracked } from '@angular/core';
import { forkJoin } from 'rxjs';
import { ApiError } from '../../../core/api/api-error';
import { Placement, PlacementUpdate, Screen, Widget } from '../../../core/models';
import { ScreensApi, WidgetsApi } from '../../../core/services';
import { DisplayStore } from '../display-store';

export const PANEL_W = 800;
export const PANEL_H = 480;
/** Boxes snap to this many pixels; stored layouts stay in plain pixels. */
export const GRID = 10;
const MIN_SIZE = 20;

export interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

export function snap(value: number, grid = GRID): number {
  return Math.round(value / grid) * grid;
}

/** Keeps the box on the panel and at least the minimum size. */
export function clampBox(box: Box): Box {
  const w = Math.min(Math.max(box.w, MIN_SIZE), PANEL_W);
  const h = Math.min(Math.max(box.h, MIN_SIZE), PANEL_H);
  return {
    w,
    h,
    x: Math.min(Math.max(box.x, 0), PANEL_W - w),
    y: Math.min(Math.max(box.y, 0), PANEL_H - h),
  };
}

function overlaps(a: Box, b: Box): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

/**
 * The widget catalog and the screen being laid out. Provided by Home: the editor sits in the
 * stage while the catalog is in a panel, and either can start editing.
 */
@Injectable()
export class LayoutStore {
  private readonly screensApi = inject(ScreensApi);
  private readonly widgetsApi = inject(WidgetsApi);
  private readonly display = inject(DisplayStore);

  /** Null until loaded. */
  readonly widgets = signal<Widget[] | null>(null);
  /** Every screen, to tell where each widget is used. */
  readonly screens = signal<Screen[]>([]);
  /** The screen being edited; null when not editing. */
  readonly editingId = signal<string | null>(null);
  readonly screen = signal<Screen | null>(null);
  readonly selectedId = signal<string | null>(null);
  /** The catalog widget being dragged, so drop targets can draw it. */
  readonly dragged = signal<Widget | null>(null);
  /** A box is being moved or resized; polls wait so they don't undo it. */
  readonly busy = signal(false);
  readonly error = signal<string | null>(null);

  readonly widgetsById = computed(() => new Map((this.widgets() ?? []).map((w) => [w.id, w])));
  readonly selected = computed(
    () => this.screen()?.placements.find((p) => p.id === this.selectedId()) ?? null,
  );

  constructor() {
    // Reloads on each display poll, so the agent's changes show up here too.
    effect(() => {
      this.display.version();
      untracked(() => {
        this.loadCatalog();
        if (this.editingId() && !this.busy()) this.loadScreen();
      });
    });
  }

  loadCatalog(): void {
    forkJoin([this.widgetsApi.list(), this.screensApi.list()]).subscribe(([widgets, screens]) => {
      this.widgets.set([...widgets].sort((a, b) => a.name.localeCompare(b.name)));
      this.screens.set(screens);
    });
  }

  edit(screenId: string, then?: () => void): void {
    this.editingId.set(screenId);
    this.selectedId.set(null);
    this.error.set(null);
    if (this.screen()?.id !== screenId) this.screen.set(null);
    this.loadScreen(then);
  }

  /** A new, hidden screen, opened in the editor. */
  create(): void {
    this.screensApi.create({ name: 'New screen', enabled: false }).subscribe((screen) => {
      this.screen.set(screen);
      this.edit(screen.id);
      this.display.refresh();
    });
  }

  close(): void {
    this.editingId.set(null);
    this.screen.set(null);
    this.selectedId.set(null);
    this.display.refresh();
  }

  rename(name: string): void {
    const screen = this.screen();
    if (!screen || !name.trim() || name === screen.name) return;
    this.patchScreen({ ...screen, name: name.trim() }, { name: name.trim() });
  }

  setEnabled(enabled: boolean): void {
    const screen = this.screen();
    if (screen) this.patchScreen({ ...screen, enabled }, { enabled });
  }

  /** Places the widget with its top-left at (x, y), or in the first free spot. */
  add(widget: Widget, at?: { x: number; y: number }): void {
    const screen = this.screen();
    if (!screen) return;
    const size = { w: widget.default_w, h: widget.default_h };
    const box = clampBox(at ? { ...at, ...size } : this.freeSpot(screen, size));
    const z = Math.max(0, ...screen.placements.map((p) => p.z + 1));
    this.screensApi
      .addPlacement(screen.id, { widget_id: widget.id, ...box, when: null, z })
      .subscribe({
        next: (placement) => {
          this.updatePlacements((list) => [...list, placement]);
          this.selectedId.set(placement.id);
          this.loadCatalog();
        },
        error: (err: unknown) => this.fail(err),
      });
  }

  /** Applied right away; reloads the screen if the server says no. */
  update(placementId: string, changes: PlacementUpdate): void {
    const screen = this.screen();
    if (!screen) return;
    this.updatePlacements((list) =>
      list.map((p) => (p.id === placementId ? { ...p, ...changes } : p)),
    );
    this.screensApi.updatePlacement(screen.id, placementId, changes).subscribe({
      next: (placement) =>
        this.updatePlacements((list) => list.map((p) => (p.id === placementId ? placement : p))),
      error: (err: unknown) => {
        this.fail(err);
        this.loadScreen();
      },
    });
  }

  bringToFront(placementId: string): void {
    const list = this.screen()?.placements ?? [];
    const top = Math.max(...list.map((p) => p.z));
    const placement = list.find((p) => p.id === placementId);
    if (placement && (placement.z < top || list.filter((p) => p.z === top).length > 1)) {
      this.update(placementId, { z: top + 1 });
    }
  }

  remove(placementId: string): void {
    const screen = this.screen();
    if (!screen) return;
    this.updatePlacements((list) => list.filter((p) => p.id !== placementId));
    if (this.selectedId() === placementId) this.selectedId.set(null);
    this.screensApi.removePlacement(screen.id, placementId).subscribe({
      next: () => this.loadCatalog(),
      error: (err: unknown) => {
        this.fail(err);
        this.loadScreen();
      },
    });
  }

  /** Fails while a screen places it. */
  deleteWidget(widget: Widget): void {
    this.widgetsApi.delete(widget.id).subscribe({
      next: () => this.widgets.update((list) => list?.filter((w) => w.id !== widget.id) ?? null),
      error: (err: unknown) => this.fail(err),
    });
  }

  private loadScreen(then?: () => void): void {
    const id = this.editingId();
    if (!id) return;
    this.screensApi.get(id).subscribe({
      next: (screen) => {
        if (this.editingId() !== screen.id) return;
        this.screen.set(screen);
        if (!screen.placements.some((p) => p.id === this.selectedId())) this.selectedId.set(null);
        then?.();
      },
      // Deleted elsewhere.
      error: () => this.close(),
    });
  }

  private patchScreen(next: Screen, changes: { name?: string; enabled?: boolean }): void {
    const before = this.screen();
    this.screen.set(next);
    this.screensApi.update(next.id, changes).subscribe({
      next: (screen) => {
        this.screen.set(screen);
        this.display.refresh();
      },
      error: (err: unknown) => {
        this.screen.set(before);
        this.fail(err);
      },
    });
  }

  private updatePlacements(change: (list: Placement[]) => Placement[]): void {
    this.screen.update((s) => (s ? { ...s, placements: change(s.placements) } : s));
  }

  private freeSpot(screen: Screen, size: { w: number; h: number }): Box {
    for (let y = 0; y + size.h <= PANEL_H; y += GRID) {
      for (let x = 0; x + size.w <= PANEL_W; x += GRID) {
        const box = { x, y, ...size };
        if (!screen.placements.some((p) => overlaps(p, box))) return box;
      }
    }
    return { x: 0, y: 0, ...size };
  }

  private fail(err: unknown): void {
    const detail = err instanceof ApiError ? err.detail : null;
    this.error.set(
      typeof detail === 'string'
        ? detail
        : Array.isArray(detail)
          ? 'That doesn’t fit on the screen.'
          : 'That didn’t work.',
    );
  }
}
