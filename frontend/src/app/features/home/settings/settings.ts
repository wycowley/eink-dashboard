import { Component, output } from '@angular/core';
import { QuietHours } from './quiet-hours/quiet-hours';
import { RunLog } from './run-log/run-log';
import { Timezone } from './timezone/timezone';
import { Usage } from './usage/usage';

/** Full-screen page behind the profile button. */
@Component({
  selector: 'app-settings',
  imports: [Timezone, QuietHours, Usage, RunLog],
  host: { '(document:keydown.escape)': 'closed.emit()' },
  templateUrl: './settings.html',
  styleUrl: './settings.css',
})
export class Settings {
  readonly closed = output<void>();
}
