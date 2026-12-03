import { Automation, JsonSchema } from '../../../core/models';
import { describeCron } from '../../../shared/format-cron';

export const pretty = (v: unknown) => JSON.stringify(v, null, 2);

export const preview = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v));

export function scheduleText(a: Automation): string {
  if (a.schedule.kind === 'manual') return 'manual';
  if (a.schedule.kind === 'on_change') return `when ${a.schedule.keys.join(', ')} changes`;
  if (a.schedule.kind === 'cron') return describeCron(a.schedule.expression);
  const s = a.schedule.every_seconds;
  if (s % 3600 === 0) return `every ${s / 3600}h`;
  if (s % 60 === 0) return `every ${s / 60}m`;
  return `every ${s}s`;
}

export function nextRun(a: Automation, now: number): string {
  if (!a.enabled || a.status === 'blocked') return '—';
  if (a.schedule.kind === 'on_change') return 'on change';
  if (a.schedule.kind === 'cron') return 'scheduled';
  if (a.schedule.kind !== 'interval') return '—';
  if (!a.last_run_at) return 'next tick';
  const due = new Date(a.last_run_at).getTime() + a.schedule.every_seconds * 1000;
  const s = Math.round((due - now) / 1000);
  return s <= 0 ? 'due now' : `in ${s}s`;
}

/** Defaults where the schema gives them, blanks otherwise. */
export function exampleInputs(schema: JsonSchema): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [name, prop] of Object.entries(schema.properties ?? {})) {
    if (prop.default !== undefined) out[name] = prop.default;
    else if (prop.enum?.length) out[name] = prop.enum[0];
    else if (prop.type === 'number' || prop.type === 'integer') out[name] = 0;
    else if (prop.type === 'boolean') out[name] = false;
    else out[name] = '';
  }
  return out;
}

/** Keys of every `{"$state": key}` in `value`. */
export function stateRefs(value: unknown): string[] {
  if (Array.isArray(value)) return value.flatMap(stateRefs);
  if (value && typeof value === 'object') {
    const entries = Object.entries(value);
    if (entries.length === 1 && entries[0][0] === '$state' && typeof entries[0][1] === 'string') {
      return [entries[0][1]];
    }
    return entries.flatMap(([, v]) => stateRefs(v));
  }
  return [];
}
