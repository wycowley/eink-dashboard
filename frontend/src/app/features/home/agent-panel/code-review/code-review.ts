import { Component, computed, input } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { CodeLine, Review } from '../../../../core/models';

interface NumberedLine extends CodeLine {
  /** In the new code; null for a removed line. */
  number: number | null;
}

/** The exact code an approval is for, what changed in it, and how its test went. */
@Component({
  selector: 'app-code-review',
  imports: [NgTemplateOutlet],
  templateUrl: './code-review.html',
  styleUrl: './code-review.css',
})
export class CodeReview {
  readonly review = input.required<Review>();

  protected readonly lines = computed<NumberedLine[]>(() => {
    let number = 0;
    return this.review().lines.map((line) => ({
      ...line,
      number: line.kind === 'removed' ? null : ++number,
    }));
  });
  protected readonly changed = computed(() => this.lines().some((l) => l.kind !== 'same'));
}
