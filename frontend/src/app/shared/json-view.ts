import { Component, computed, input } from '@angular/core';

/** Pretty-printed JSON (or plain text, shown as-is). */
@Component({
  selector: 'app-json-view',
  template: `<pre class="json">{{ text() }}</pre>`,
})
export class JsonView {
  readonly value = input<unknown>();
  protected readonly text = computed(() => {
    const v = this.value();
    return typeof v === 'string' ? v : JSON.stringify(v, null, 2);
  });
}
