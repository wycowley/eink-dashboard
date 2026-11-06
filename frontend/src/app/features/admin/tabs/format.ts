import { Automation, JsonSchema } from '../../../core/models';

export const pretty = (v: unknown) => JSON.stringify(v, null, 2);

export const preview = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v));

export function scheduleText(a: Automation): string {
  if (a.schedule.kind === 'manual') return 'manual';
  const s = a.schedule.every_seconds;
  if (s % 3600 === 0) return `every ${s / 3600}h`;
  if (s % 60 === 0) return `every ${s / 60}m`;
  return `every ${s}s`;
}

/** When an interval automation becomes due (the scheduler picks it up on its next tick). */
export function nextRun(a: Automation, now: number): string {
  if (a.schedule.kind !== 'interval' || !a.enabled || a.status === 'blocked') return '—';
  if (!a.last_run_at) return 'next tick';
  const due = new Date(a.last_run_at).getTime() + a.schedule.every_seconds * 1000;
  const s = Math.round((due - now) / 1000);
  return s <= 0 ? 'due now' : `in ${s}s`;
}

/** Example tool inputs from its JSON schema: defaults where given, blanks otherwise. */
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
