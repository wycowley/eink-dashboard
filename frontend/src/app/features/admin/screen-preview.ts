import { Component, computed, inject, signal } from '@angular/core';
import { DomSanitizer } from '@angular/platform-browser';
import { ApiClient } from '../../core/api/api-client';

interface ScreenSummary {
  id: string;
  name: string;
}

/** Bare-bones preview for testing: the panel image, and the HTML page it is taken from. */
@Component({
  selector: 'app-screen-preview',
  template: `
    <section class="panel">
      <div class="panel-head">
        <h2>Screen preview</h2>
        <span class="spacer"></span>
        <select class="input" aria-label="Screen" [value]="screenId() ?? ''"
          (change)="screenId.set($any($event.target).value || null)">
          <option value="">Choose a screen…</option>
          @for (screen of screens(); track screen.id) {
            <option [value]="screen.id">{{ screen.name }}</option>
          }
        </select>
        <button class="btn" type="button" (click)="reload()">Reload</button>
      </div>
      <div class="preview">
        @if (src(); as url) {
          <div class="muted small">Panel image (what the display shows)</div>
          <img alt="Panel image" width="800" height="480" [src]="imageSrc()" />
          <div class="muted small">HTML page</div>
          <iframe title="Screen preview" sandbox width="800" height="480" [src]="url"></iframe>
        } @else {
          <span class="muted small">
            {{ screens().length ? 'No screen chosen.' : 'No screens yet.' }}
          </span>
        }
      </div>
    </section>
  `,
  styles: `
    .preview { display: flex; flex-direction: column; gap: 6px; padding: 12px; overflow: auto; }
    .preview iframe, .preview img { display: block; flex: none; border: 1px solid #000; background: #fff; }
  `,
})
export class ScreenPreview {
  private readonly api = inject(ApiClient);
  private readonly sanitizer = inject(DomSanitizer);

  protected readonly screens = signal<ScreenSummary[]>([]);
  protected readonly screenId = signal<string | null>(null);
  private readonly version = signal(0);

  protected readonly src = computed(() => {
    const id = this.screenId();
    if (!id) return null;
    const url = `/render/${encodeURIComponent(id)}?v=${this.version()}`;
    return this.sanitizer.bypassSecurityTrustResourceUrl(url);
  });

  protected readonly imageSrc = computed(
    () => `/render/${encodeURIComponent(this.screenId() ?? '')}.png?v=${this.version()}`,
  );

  constructor() {
    this.reload();
  }

  /** Refetches the screen list and re-renders the chosen screen. */
  protected reload(): void {
    this.api.get<ScreenSummary[]>('/screens').subscribe((screens) => {
      this.screens.set(screens);
      if (!screens.some((s) => s.id === this.screenId())) {
        this.screenId.set(screens[0]?.id ?? null);
      }
      this.version.update((v) => v + 1);
    });
  }
}
