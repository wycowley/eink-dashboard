import { Component, DestroyRef, computed, inject, signal } from '@angular/core';
import { switchMap, timer } from 'rxjs';
import { DisplayStatus } from '../../core/models';
import { DisplayApi, ScreensApi } from '../../core/services';

const POLL_MS = 30_000;

@Component({
  selector: 'app-home',
  template: `
    <main class="stage">
      @if (imageSrc(); as src) {
        <figure class="display" animate.enter="rise-in">
          <img [src]="src" [alt]="activeName()" width="800" height="480" />
          @if (dots().length > 1) {
            <nav class="dots" aria-label="Screens">
              @for (dot of dots(); track dot.id) {
                <button
                  type="button"
                  class="dot"
                  [class.active]="dot.active"
                  [attr.aria-label]="dot.name"
                  [attr.aria-current]="dot.active ? 'true' : null"
                  [title]="dot.name"
                  (click)="show(dot.id)"
                ></button>
              }
            </nav>
          }
        </figure>
        <input
          class="prompt"
          animate.enter="rise-in delayed"
          type="text"
          placeholder="What should your display show?"
          aria-label="Ask for a change to your display"
        />
      } @else if (empty()) {
        <p class="placeholder" animate.enter="rise-in">No screens yet.</p>
      }
    </main>
  `,
  styles: `
    .stage {
      min-height: 100dvh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 32px;
      padding: 16px;
    }
    .display {
      position: relative;
      margin: 0;
      width: min(800px, 100%);
      aspect-ratio: 800 / 480;
      border-radius: var(--radius);
      box-shadow: var(--shadow-float);
      background: #fff;
      overflow: hidden;
    }
    .display img {
      display: block;
      width: 100%;
      height: 100%;
    }
    .dots {
      position: absolute;
      left: 50%;
      bottom: 10px;
      transform: translateX(-50%);
      display: flex;
      gap: 2px;
    }
    .dot {
      width: 22px;
      height: 22px;
      padding: 0;
      border: none;
      background: none;
      cursor: pointer;
      display: grid;
      place-items: center;
    }
    .dot::after {
      content: '';
      width: 7px;
      height: 7px;
      border-radius: 999px;
      /* The panel image is always white, so dots are dark in both themes. */
      background: #000;
      opacity: 0.25;
      transition:
        width 250ms ease,
        opacity 250ms ease,
        background-color 250ms ease;
    }
    .dot:hover::after {
      opacity: 0.5;
    }
    .dot.active::after {
      width: 18px;
      opacity: 1;
      background: var(--accent);
    }
    .dot:focus-visible {
      outline: 1.5px solid var(--accent);
      border-radius: 999px;
    }
    .prompt {
      width: min(800px, 100%);
      padding: 12px 18px;
      border: none;
      border-radius: var(--radius);
      background: var(--surface);
      color: var(--ink);
      box-shadow: var(--shadow-float);
      outline: none;
      caret-color: var(--accent);
    }
    .prompt::placeholder {
      color: var(--muted);
    }
    .prompt:focus-visible {
      box-shadow: var(--shadow-float), 0 0 0 1.5px var(--accent);
    }
    .placeholder {
      color: var(--muted);
    }

    .rise-in {
      animation: rise-in 600ms cubic-bezier(0.2, 0.7, 0.2, 1) both;
    }
    .delayed {
      animation-delay: 250ms;
    }
    @keyframes rise-in {
      from {
        opacity: 0;
        transform: translateY(10px);
      }
    }
    @media (prefers-reduced-motion: reduce) {
      @keyframes rise-in {
        from {
          opacity: 0;
        }
      }
    }
  `,
})
export class Home {
  private readonly displayApi = inject(DisplayApi);
  private readonly screensApi = inject(ScreensApi);

  private readonly status = signal<DisplayStatus | null>(null);
  // Panel images by screen id, as object URLs.
  private readonly images = new Map<string, string>();
  /** Stays on the previous screen's image until the next one has loaded. */
  protected readonly imageSrc = signal<string | null>(null);

  private readonly activeId = computed(() => this.status()?.screen_id ?? null);
  protected readonly activeName = computed(
    () => this.status()?.screens.find((s) => s.id === this.activeId())?.name ?? '',
  );
  protected readonly empty = computed(() => this.status()?.screen_id === null);
  protected readonly dots = computed(() =>
    (this.status()?.screens ?? []).map((s) => ({ ...s, active: s.id === this.activeId() })),
  );

  constructor() {
    const poll = timer(0, POLL_MS)
      .pipe(switchMap(() => this.displayApi.status()))
      .subscribe((status) => this.apply(status));

    inject(DestroyRef).onDestroy(() => {
      poll.unsubscribe();
      for (const url of this.images.values()) URL.revokeObjectURL(url);
    });
  }

  protected show(screenId: string): void {
    if (screenId === this.activeId()) return;
    this.displayApi.pin(screenId).subscribe((status) => this.apply(status));
  }

  private apply(status: DisplayStatus): void {
    const changed = status.screen_id !== this.activeId();
    this.status.set(status);
    if (changed && status.screen_id) this.loadImage(status.screen_id);
  }

  /** Shows the cached image right away, then a fresh render. */
  private loadImage(screenId: string): void {
    const cached = this.images.get(screenId);
    if (cached) this.imageSrc.set(cached);
    this.screensApi.image(screenId).subscribe((png) => {
      const url = URL.createObjectURL(png);
      this.images.set(screenId, url);
      if (this.activeId() === screenId) this.imageSrc.set(url);
      if (cached && this.imageSrc() !== cached) URL.revokeObjectURL(cached);
    });
  }
}
