import { Component, input, output } from '@angular/core';
import { SecretRequest } from '../../../core/models';

/** A secure box for a key the agent asked for. The value goes straight to the backend. */
@Component({
  selector: 'app-secret-card',
  templateUrl: './secret-card.html',
  styleUrl: './secret-card.css',
})
export class SecretCard {
  readonly request = input.required<SecretRequest>();
  readonly sending = input(false);
  readonly error = input<string | undefined>();
  /** The key, or null to only approve new hosts for the stored one. */
  readonly save = output<string | null>();
  readonly cancel = output<void>();

  protected submit(event: Event, field: HTMLInputElement): void {
    event.preventDefault();
    const value = field.value.trim();
    if (!value && !this.request().has_value) return field.focus();
    this.save.emit(value || null);
    field.value = '';
  }
}
