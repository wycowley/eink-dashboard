import { Component, computed, input } from '@angular/core';

/** How full the thread's context is, against the size where a new thread is suggested. */
@Component({
  selector: 'app-context-meter',
  host: {
    role: 'meter',
    'aria-label': 'How full this conversation is',
    'aria-valuemin': '0',
    'aria-valuemax': '100',
    '[attr.aria-valuenow]': 'percent()',
    '[class.full]': 'tokens() >= nudge()',
    '[title]': 'title()',
  },
  template: `
    <svg viewBox="0 0 20 20" aria-hidden="true">
      <circle class="track" cx="10" cy="10" r="8" />
      <circle class="fill" cx="10" cy="10" r="8" pathLength="100" [attr.stroke-dasharray]="percent() + ' 100'" />
    </svg>
    {{ percent() }}%
  `,
  styleUrl: './context-meter.css',
})
export class ContextMeter {
  readonly tokens = input.required<number>();
  readonly nudge = input.required<number>();

  protected readonly percent = computed(() =>
    Math.min(100, Math.round((this.tokens() / this.nudge()) * 100)),
  );
  protected readonly title = computed(
    () =>
      `This conversation is ${thousands(this.tokens())} tokens long. ` +
      `Past ${thousands(this.nudge())}, a new one works better.`,
  );
}

function thousands(tokens: number): string {
  return tokens >= 1000 ? `${Math.round(tokens / 1000)}k` : String(tokens);
}
