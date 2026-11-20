import { Component, input, output, signal } from '@angular/core';
import { SignInRequest } from '../../../core/models';

/**
 * Sign in on the service's own site, in a new tab. The relay brings the browser back
 * to the dashboard, which closes this card; the agent's turn waits until then.
 */
@Component({
  selector: 'app-sign-in-card',
  templateUrl: './sign-in-card.html',
  styleUrl: './approval-card.css',
})
export class SignInCard {
  readonly request = input.required<SignInRequest>();
  readonly sending = input(false);
  readonly error = input<string | undefined>();
  readonly cancel = output<void>();
  /** The sign-in page has been opened. */
  protected readonly opened = signal(false);
}
