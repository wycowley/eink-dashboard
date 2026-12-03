import { Automation } from '../../../core/models';
import { ago } from '../../../shared/relative-time';
import { exampleInputs, nextRun, scheduleText, stateRefs } from './format';

const base: Automation = {
  id: 'a',
  name: 'weather',
  description: '',
  schedule: { kind: 'interval', every_seconds: 60 },
  tool: 'weather',
  inputs: {},
  output_key: 'weather.now',
  enabled: true,
  status: 'active',
  last_run_at: null,
  last_run_status: null,
  last_error: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

describe('admin formatting', () => {
  it('describes schedules', () => {
    expect(scheduleText(base)).toBe('every 1m');
    expect(scheduleText({ ...base, schedule: { kind: 'interval', every_seconds: 7200 } })).toBe('every 2h');
    expect(scheduleText({ ...base, schedule: { kind: 'cron', expression: '0 7 * * 1-5' } })).toBe(
      'Weekdays at 7:00 AM',
    );
    expect(scheduleText({ ...base, schedule: { kind: 'manual' } })).toBe('manual');
    expect(scheduleText({ ...base, schedule: { kind: 'on_change', keys: ['a', 'b'] } })).toBe(
      'when a, b changes',
    );
  });

  it('computes when an interval automation is next due', () => {
    const last = Date.parse('2026-01-01T00:00:00Z');
    const ran = { ...base, last_run_at: '2026-01-01T00:00:00Z' };
    expect(nextRun(base, last)).toBe('next tick');
    expect(nextRun(ran, last + 15_000)).toBe('in 45s');
    expect(nextRun(ran, last + 61_000)).toBe('due now');
    expect(nextRun({ ...ran, enabled: false }, last)).toBe('—');
    expect(nextRun({ ...base, schedule: { kind: 'on_change', keys: ['a'] } }, last)).toBe('on change');
    expect(nextRun({ ...base, schedule: { kind: 'cron', expression: '0 7 * * *' } }, last)).toBe(
      'scheduled',
    );
  });

  it('finds state references in inputs', () => {
    expect(
      stateRefs({ a: { $state: 'email.latest' }, b: [{ $state: 'x' }, 1], c: { $state: 'y', other: 1 } }),
    ).toEqual(['email.latest', 'x']);
  });

  it('builds example tool inputs from a JSON schema', () => {
    expect(
      exampleInputs({
        properties: {
          location: { type: 'string' },
          units: { type: 'string', enum: ['metric', 'imperial'], default: 'metric' },
          days: { type: 'integer' },
        },
      }),
    ).toEqual({ location: '', units: 'metric', days: 0 });
  });

  it('formats relative times', () => {
    const now = Date.parse('2026-01-01T01:00:00Z');
    expect(ago(null, now)).toBe('never');
    expect(ago('2026-01-01T00:59:30Z', now)).toBe('30s ago');
    expect(ago('2026-01-01T00:58:55Z', now)).toBe('1m 5s ago');
  });
});
