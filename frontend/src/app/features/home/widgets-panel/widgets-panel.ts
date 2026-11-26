import { Component, computed, inject, signal } from '@angular/core';
import { Widget } from '../../../core/models';
import { WidgetFrame } from '../../../shared/widget-frame/widget-frame';
import { DisplayStore } from '../display-store';
import { LayoutStore } from '../screen-editor/layout-store';

/** Tallest a thumbnail gets, in CSS pixels. */
const THUMB_MAX_H = 150;

/**
 * Every widget, live. Drag one onto the screen to add it (which opens the editor), or start a
 * new screen and build it from these.
 */
@Component({
  selector: 'app-widgets-panel',
  imports: [WidgetFrame],
  templateUrl: './widgets-panel.html',
  styleUrls: ['../panel.css', './widgets-panel.css'],
})
export class WidgetsPanel {
  protected readonly layout = inject(LayoutStore);
  protected readonly display = inject(DisplayStore);

  protected readonly confirming = signal<string | null>(null);

  protected readonly editingName = computed(() =>
    this.layout.editingId() ? (this.layout.screen()?.name ?? 'this screen') : null,
  );

  protected readonly cards = computed(() => {
    const widgets = this.layout.widgets();
    if (!widgets) return null;
    const screens = this.layout.screens();
    const editing = this.layout.screen();
    return widgets.map((widget) => {
      const usedOn = screens.filter((s) =>
        // The edited screen's placements are fresher than the list's.
        (s.id === editing?.id ? editing : s).placements.some((p) => p.widget_id === widget.id),
      );
      return {
        widget,
        thumbWidth: `min(100%, ${Math.round((THUMB_MAX_H * widget.default_w) / widget.default_h)}px)`,
        usedOn: usedOn.length
          ? `On ${usedOn.map((s) => s.name).join(', ')}`
          : 'Not on a screen yet',
        unused: !usedOn.length,
        confirming: this.confirming() === widget.id,
      };
    });
  });

  protected dragStart(event: DragEvent, widget: Widget): void {
    this.layout.dragged.set(widget);
    if (event.dataTransfer) {
      event.dataTransfer.effectAllowed = 'copy';
      event.dataTransfer.setData('text/plain', widget.name);
    }
  }

  protected dragEnd(): void {
    this.layout.dragged.set(null);
  }
}
