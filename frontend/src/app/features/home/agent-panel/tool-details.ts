import { Component, computed, input } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';

/** One line of a readable value: a label and a value, or a group of lines. */
export interface DetailNode {
  label: string | null;
  text?: string;
  children?: DetailNode[];
  hidden?: boolean;
}

const SECRET_KEY = /(api[_-]?key|secret|token|password|passwd|authorization|bearer|credential|cookie)/i;
const SECRET_VALUE = /^(bearer\s|sk-|ghp_|xox[abp]-|ya29\.)/i;
const MAX_TEXT = 2000;
const MAX_ITEMS = 25;
const MAX_DEPTH = 4;

/** What a step was asked to do and what came back, without raw JSON or secret values. */
@Component({
  selector: 'app-tool-details',
  imports: [NgTemplateOutlet],
  templateUrl: './tool-details.html',
  styleUrl: './tool-details.css',
})
export class ToolDetails {
  readonly args = input('');
  readonly output = input<string | undefined>();
  readonly failed = input(false);

  protected readonly input = computed(() => describe(this.args()));
  protected readonly result = computed(() => {
    const output = this.output();
    return output === undefined ? null : describe(output);
  });
}

/** A tool's JSON text (or plain text) as readable lines. */
export function describe(raw: string): DetailNode[] {
  const text = raw.trim();
  if (!text) return [];
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return [{ label: null, text: clip(text) }];
  }
  if (value && typeof value === 'object') {
    if (Array.isArray(value) && !value.length) return [{ label: null, text: 'Nothing' }];
    if (!Array.isArray(value) && !Object.keys(value).length) return [];
  }
  return nodes(value, 0);
}

function nodes(value: unknown, depth: number): DetailNode[] {
  if (Array.isArray(value)) {
    const shown = value.slice(0, MAX_ITEMS).map((item) => node(null, item, depth));
    if (value.length > MAX_ITEMS) shown.push({ label: null, text: `…and ${value.length - MAX_ITEMS} more` });
    return shown;
  }
  if (value && typeof value === 'object') {
    return Object.entries(value).map(([key, v]) => node(key, v, depth));
  }
  return [{ label: null, text: scalar(value) }];
}

function node(key: string | null, value: unknown, depth: number): DetailNode {
  const label = key === null ? null : humanize(key);
  if (key !== null && SECRET_KEY.test(key) && value !== null && value !== '' && typeof value !== 'boolean') {
    return { label, text: 'Hidden', hidden: true };
  }
  if (typeof value === 'string' && SECRET_VALUE.test(value)) return { label, text: 'Hidden', hidden: true };
  if (value && typeof value === 'object') {
    if (Array.isArray(value) && !value.length) return { label, text: 'None' };
    if (Array.isArray(value) && value.every((v) => v === null || typeof v !== 'object')) {
      const joined = value.map(scalar).join(', ');
      if (joined.length <= 120) return { label, text: joined };
    }
    if (depth >= MAX_DEPTH) return { label, text: clip(JSON.stringify(value)) };
    return { label, children: nodes(value, depth + 1) };
  }
  return { label, text: scalar(value) };
}

function scalar(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (value === true) return 'Yes';
  if (value === false) return 'No';
  return clip(String(value));
}

function clip(text: string): string {
  return text.length > MAX_TEXT ? text.slice(0, MAX_TEXT) + '…' : text;
}

/** `output_key` → "Output key", `everySeconds` → "Every seconds". */
function humanize(key: string): string {
  const words = key
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/[_\-.]+/g, ' ')
    .trim()
    .toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}
