import { Component, DestroyRef, ElementRef, computed, inject, input, signal } from '@angular/core';
import { DomSanitizer } from '@angular/platform-browser';
import { ScreensApi } from '../../core/services';

const PANEL_WIDTH = 800;

/**
 * A screen rendered live, scaled to the host's width. Projected content
 * (controls, later the drag layer) sits on top in panel-sized space.
 */
@Component({
  selector: 'app-screen-preview',
  templateUrl: './screen-preview.html',
  styleUrl: './screen-preview.css',
})
export class ScreenPreview {
  private readonly screensApi = inject(ScreensApi);
  private readonly sanitizer = inject(DomSanitizer);

  readonly screenId = input.required<string>();
  /** Accessible name for the frame. */
  readonly label = input('');
  /** Change it to reload the frame, e.g. after state updates. */
  readonly version = input(0);

  protected readonly scale = signal(1);
  protected readonly src = computed(() =>
    this.sanitizer.bypassSecurityTrustResourceUrl(
      `${this.screensApi.pageUrl(this.screenId())}?v=${this.version()}`,
    ),
  );

  constructor() {
    const observer = new ResizeObserver(([entry]) =>
      this.scale.set(entry.contentRect.width / PANEL_WIDTH),
    );
    observer.observe(inject(ElementRef).nativeElement);
    inject(DestroyRef).onDestroy(() => observer.disconnect());
  }
}
