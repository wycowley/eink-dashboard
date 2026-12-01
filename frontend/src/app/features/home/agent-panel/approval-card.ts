import { Component, ElementRef, afterNextRender, inject, input, output } from '@angular/core';
import { ApprovalRequest } from '../../../core/models';
import { CodeReview } from './code-review/code-review';

/** Approve or decline something the agent wants to do. The turn waits for the answer. */
@Component({
  selector: 'app-approval-card',
  imports: [CodeReview],
  templateUrl: './approval-card.html',
  styleUrl: './approval-card.css',
})
export class ApprovalCard {
  readonly request = input.required<ApprovalRequest>();
  readonly sending = input(false);
  readonly error = input<string | undefined>();
  readonly approve = output<void>();
  readonly decline = output<void>();

  constructor() {
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    // The chat follows its end, which would show the buttons without the code.
    afterNextRender(() => {
      if (this.request().review?.kind === 'tool') host.scrollIntoView({ block: 'start' });
    });
  }
}
