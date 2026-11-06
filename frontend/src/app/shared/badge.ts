import { Component, input } from '@angular/core';

export type Tone = 'ok' | 'warn' | 'err' | 'neutral';

@Component({
  selector: 'app-badge',
  template: `<span class="badge" [class]="tone()"><ng-content /></span>`,
})
export class Badge {
  readonly tone = input<Tone>('neutral');
}
