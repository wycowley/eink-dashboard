import { Component, computed, inject, signal } from '@angular/core';
import { UsageSource, UsageTotals } from '../../../../core/models';
import { compact, money } from '../format';
import { UsageStore } from './usage-store';

export type Metric = 'cost' | 'tokens';

interface Series {
  key: UsageSource;
  label: string;
  blurb: string;
}

const SERIES: Series[] = [
  { key: 'agent', label: 'Agent sessions', blurb: 'Chatting with the agent to build things' },
  { key: 'automation', label: 'Automations', blurb: 'LLM steps that run on a schedule' },
  { key: 'other', label: 'Other', blurb: 'Everything else, like tests' },
];

const RANGES = [
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
];

const EMPTY: UsageTotals = {
  calls: 0,
  input_tokens: 0,
  cached_input_tokens: 0,
  output_tokens: 0,
  reasoning_tokens: 0,
  cost_usd: null,
  unpriced_calls: 0,
};

/** What the LLM has cost, split by agent and automations; the breakdown opens on demand. */
@Component({
  selector: 'app-usage',
  providers: [UsageStore],
  templateUrl: './usage.html',
  styleUrls: ['../section.css', './usage.css'],
})
export class Usage {
  protected readonly store = inject(UsageStore);
  protected readonly details = signal(false);

  protected readonly ranges = RANGES;
  protected readonly metric = signal<Metric>('cost');
  /** Index of the hovered day column. */
  protected readonly hovered = signal<number | null>(null);

  protected readonly vm = computed(() => {
    const summary = this.store.summary();
    if (!summary) return null;
    const metric = this.metric();
    const value = (t: UsageTotals) => (metric === 'cost' ? (t.cost_usd ?? 0) : tokens(t));
    const fmt = (v: number) => (metric === 'cost' ? money(v) : compact(v));

    const bySource = new Map<UsageSource, UsageTotals>();
    for (const d of summary.by_day) bySource.set(d.source, add(bySource.get(d.source), d));
    const active = SERIES.filter((s) => s.key !== 'other' || bySource.has('other'));
    const total = value(summary.totals);

    const series = active.map((s) => {
      const t = bySource.get(s.key) ?? EMPTY;
      const v = value(t);
      return {
        ...s,
        value: fmt(v),
        share: total > 0 ? (v / total) * 100 : 0,
        percent: total > 0 ? `${Math.round((v / total) * 100)}%` : '—',
        detail: `${metric === 'cost' ? `${compact(tokens(t))} tokens` : money(t.cost_usd ?? 0)} · ${t.calls} ${t.calls === 1 ? 'call' : 'calls'}`,
      };
    });

    const days = lastDays(summary.days).map((day) => {
      const rows = summary.by_day.filter((d) => d.day === day);
      const parts = active.map((s) => {
        const row = rows.find((r) => r.source === s.key);
        return { key: s.key, label: s.label, raw: row ? value(row) : 0 };
      });
      return { day, parts, sum: parts.reduce((a, p) => a + p.raw, 0) };
    });
    const max = niceMax(Math.max(0, ...days.map((d) => d.sum)));
    const columns = days.map((d) => ({
      day: d.day,
      label: dayLabel(d.day),
      total: fmt(d.sum),
      parts: d.parts.map((p) => ({
        ...p,
        value: fmt(p.raw),
        height: max ? (p.raw / max) * 100 : 0,
      })),
    }));
    const ticks = [1, 0.5, 0].map((f) => ({ label: fmt(max * f), bottom: f * 100 }));
    const step = Math.ceil(columns.length / 6);
    const axis = columns
      .map((c, i) => ({
        label: c.label,
        left: ((i + 0.5) / columns.length) * 100,
        show: i % step === 0,
      }))
      .filter((a) => a.show);

    const topCost = Math.max(0, ...summary.by_automation.map((a) => value(a)));
    const automations = summary.by_automation.slice(0, 8).map((a) => ({
      id: a.automation_id,
      name: a.automation_name ?? 'Deleted automation',
      deleted: a.automation_name === null,
      value: fmt(value(a)),
      width: topCost ? (value(a) / topCost) * 100 : 0,
      detail: `${a.calls} ${a.calls === 1 ? 'run' : 'runs'}`,
    }));

    const t = summary.totals;
    return {
      empty: t.calls === 0,
      cost: money(t.cost_usd ?? 0),
      tokens: compact(tokens(t)),
      calls: t.calls,
      cached: t.input_tokens ? Math.round((t.cached_input_tokens / t.input_tokens) * 100) : 0,
      perDay: money((t.cost_usd ?? 0) / summary.days),
      unpriced: t.unpriced_calls,
      series,
      columns,
      dense: columns.length > 40,
      ticks,
      axis,
      automations,
      metricLabel: metric === 'cost' ? 'Cost' : 'Tokens',
      metricWord: metric === 'cost' ? 'cost' : 'tokens',
    };
  });

  protected readonly tooltip = computed(() => {
    const i = this.hovered();
    const vm = this.vm();
    if (i === null || !vm) return null;
    const col = vm.columns[i];
    return { ...col, left: ((i + 0.5) / vm.columns.length) * 100, flip: i > vm.columns.length / 2 };
  });

  protected setDays(days: number): void {
    this.hovered.set(null);
    this.store.days.set(days);
  }
}

function tokens(t: UsageTotals): number {
  return t.input_tokens + t.output_tokens;
}

function add(a: UsageTotals | undefined, b: UsageTotals): UsageTotals {
  const base = a ?? EMPTY;
  return {
    calls: base.calls + b.calls,
    input_tokens: base.input_tokens + b.input_tokens,
    cached_input_tokens: base.cached_input_tokens + b.cached_input_tokens,
    output_tokens: base.output_tokens + b.output_tokens,
    reasoning_tokens: base.reasoning_tokens + b.reasoning_tokens,
    cost_usd:
      base.cost_usd === null && b.cost_usd === null
        ? null
        : (base.cost_usd ?? 0) + (b.cost_usd ?? 0),
    unpriced_calls: base.unpriced_calls + b.unpriced_calls,
  };
}

/** UTC days, oldest first, ending today. */
function lastDays(count: number): string[] {
  const today = Date.now();
  return Array.from({ length: count }, (_, i) =>
    new Date(today - (count - 1 - i) * 86_400_000).toISOString().slice(0, 10),
  );
}

function dayLabel(day: string): string {
  return new Date(`${day}T12:00:00Z`).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  });
}

/** A round number at or above `v`, so the axis reads cleanly. */
function niceMax(v: number): number {
  if (v <= 0) return 0;
  const pow = 10 ** Math.floor(Math.log10(v));
  const step = [1, 2, 2.5, 5, 10].find((s) => s * pow >= v) ?? 10;
  return step * pow;
}
