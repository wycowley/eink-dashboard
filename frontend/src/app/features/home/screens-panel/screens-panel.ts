import { Component, computed, inject, output, signal } from '@angular/core';
import {
  CdkDrag,
  CdkDragDrop,
  CdkDropList,
  moveItemInArray,
  transferArrayItem,
} from '@angular/cdk/drag-drop';
import { StateCondition } from '../../../core/models';
import { ScreenPreview } from '../../../shared/screen-preview/screen-preview';
import { DisplayStore } from '../display-store';
import { ScreensStore } from './screens-store';

const OP_TEXT: Record<StateCondition['op'], string> = {
  exists: 'has a value',
  truthy: 'is on',
  eq: 'is',
  ne: 'is not',
  gt: 'is above',
  lt: 'is below',
  within: 'is within the last',
  older_than: 'is older than',
};

function triggerText(when: StateCondition): string {
  const value = when.op === 'exists' || when.op === 'truthy' ? '' : ` ${String(when.value)}`;
  const target = when.path ? `${when.key}.${when.path}` : when.key;
  return `Takes over when ${target} ${OP_TEXT[when.op]}${value}`;
}

/**
 * Shown (enabled) screens in knob order, then hidden (disabled) ones behind a toggle. Dragging
 * reorders them or moves them between the two lists.
 */
@Component({
  selector: 'app-screens-panel',
  imports: [ScreenPreview, CdkDropList, CdkDrag],
  providers: [ScreensStore],
  templateUrl: './screens-panel.html',
  styleUrl: './screens-panel.css',
})
export class ScreensPanel {
  protected readonly store = inject(ScreensStore);
  protected readonly display = inject(DisplayStore);
  /** Asks Home to open the layout editor on a screen. */
  readonly edit = output<string>();
  /** Asks Home for a new screen in the editor. */
  readonly create = output<void>();

  protected readonly showDisabled = signal(false);
  /** The disabled screen whose delete button is asking for a second click. */
  protected readonly confirming = signal<string | null>(null);

  protected readonly enabled = computed(() =>
    (this.store.screens() ?? [])
      .filter((s) => s.enabled)
      .map((s, i) => {
        const active = s.id === this.display.activeId();
        const role = s.rules.when ? triggerText(s.rules.when) : i === 0 ? 'Home screen' : '';
        return {
          ...s,
          active,
          detail: active ? ['Showing', role].filter(Boolean).join(' · ') : role,
        };
      }),
  );
  protected readonly disabled = computed(() =>
    (this.store.screens() ?? [])
      .filter((s) => !s.enabled)
      .map((s) => ({ ...s, detail: s.rules.when ? triggerText(s.rules.when) : '' })),
  );

  /** Each list's `cdkDropListData` is its name: "enabled" or "disabled". */
  protected drop(event: CdkDragDrop<string>): void {
    const lists = {
      enabled: this.enabled().map((s) => s.id),
      disabled: this.disabled().map((s) => s.id),
    };
    const pick = (name: string) => (name === 'enabled' ? lists.enabled : lists.disabled);
    const from = pick(event.previousContainer.data);
    const to = pick(event.container.data);
    if (from === to) {
      if (event.previousIndex === event.currentIndex) return;
      moveItemInArray(to, event.previousIndex, event.currentIndex);
    } else {
      transferArrayItem(from, to, event.previousIndex, event.currentIndex);
    }
    this.store.arrange(lists);
  }
}
