import { Component, DestroyRef, ElementRef, computed, inject, input, signal } from '@angular/core';
import { DomSanitizer } from '@angular/platform-browser';
import { WidgetsApi } from '../../core/services';

/** One widget rendered live at `w`x`h`, scaled to the host's width. */
@Component({
  selector: 'app-widget-frame',
  host: { '[style.aspect-ratio]': 'w() + " / " + h()' },
  templateUrl: './widget-frame.html',
  styleUrl: './widget-frame.css',
})
export class WidgetFrame {
  private readonly widgetsApi = inject(WidgetsApi);
  private readonly sanitizer = inject(DomSanitizer);

  readonly widgetId = input.required<string>();
  readonly w = input.required<number>();
  readonly h = input.required<number>();
  /** Accessible name for the frame. */
  readonly label = input('');
  /** Change it to reload the frame. */
  readonly version = input(0);

  private readonly width = signal(0);
  protected readonly scale = computed(() => this.width() / this.w() || 1);
  protected readonly src = computed(() =>
    this.sanitizer.bypassSecurityTrustResourceUrl(
      `${this.widgetsApi.pageUrl(this.widgetId(), this.w(), this.h())}&v=${this.version()}`,
    ),
  );

  constructor() {
    const observer = new ResizeObserver(([entry]) => this.width.set(entry.contentRect.width));
    observer.observe(inject(ElementRef).nativeElement);
    inject(DestroyRef).onDestroy(() => observer.disconnect());
  }
}
