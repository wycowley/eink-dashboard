import { Component, input, output } from '@angular/core';
import { ApprovalRequest } from '../../../core/models';

/** Approve or decline something the agent wants to do. The turn waits for the answer. */
@Component({
  selector: 'app-approval-card',
  templateUrl: './approval-card.html',
  styleUrl: './approval-card.css',
})
export class ApprovalCard {
  readonly request = input.required<ApprovalRequest>();
  readonly sending = input(false);
  readonly error = input<string | undefined>();
  readonly approve = output<void>();
  readonly decline = output<void>();
}
