const DOW_NAMES: Record<string, number> = {
  sun: 0,
  mon: 1,
  tue: 2,
  wed: 3,
  thu: 4,
  fri: 5,
  sat: 6,
};

const DOW_PLURAL = [
  'Sundays',
  'Mondays',
  'Tuesdays',
  'Wednesdays',
  'Thursdays',
  'Fridays',
  'Saturdays',
];
const DOW_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

function formatTime(hour: number, minute: number): string {
  const period = hour < 12 ? 'AM' : 'PM';
  const h12 = hour % 12 || 12;
  return `${h12}:${String(minute).padStart(2, '0')} ${period}`;
}

function formatHour(hour: number): string {
  const period = hour < 12 ? 'AM' : 'PM';
  const h12 = hour % 12 || 12;
  return `${h12} ${period}`;
}

function parseIntInRange(token: string, lo: number, hi: number): number | null {
  if (!/^\d+$/.test(token)) return null;
  const n = Number(token);
  return n >= lo && n <= hi ? n : null;
}

function parseDowAtom(token: string): number | null {
  const named = DOW_NAMES[token.toLowerCase()];
  if (named !== undefined) return named;
  const n = parseIntInRange(token, 0, 7);
  if (n === null) return null;
  return n === 7 ? 0 : n;
}

function parseDowSet(field: string): { label: string; wild: boolean } | null {
  if (field === '*') return { label: 'Every day', wild: true };
  const dows = new Set<number>();
  for (const part of field.split(',')) {
    if (!part || part.includes('/')) return null;
    if (part.includes('-')) {
      const [a, b, ...rest] = part.split('-');
      if (rest.length || !a || !b) return null;
      const start = parseDowAtom(a);
      const end = parseDowAtom(b);
      if (start === null || end === null || start > end) return null;
      for (let d = start; d <= end; d++) dows.add(d);
    } else {
      const d = parseDowAtom(part);
      if (d === null) return null;
      dows.add(d);
    }
  }
  if (dows.size === 7) return { label: 'Every day', wild: true };
  const sorted = [...dows].sort((a, b) => ((a + 6) % 7) - ((b + 6) % 7));
  const key = sorted.join(',');
  if (key === '1,2,3,4,5') return { label: 'Weekdays', wild: false };
  if (key === '6,0') return { label: 'Weekends', wild: false };
  if (sorted.length === 1) return { label: DOW_PLURAL[sorted[0]], wild: false };
  return { label: sorted.map((d) => DOW_SHORT[d]).join(', '), wild: false };
}

function stepValue(field: string, max: number): number | null {
  if (!field.startsWith('*/')) return null;
  return parseIntInRange(field.slice(2), 1, max);
}

function daySuffix(dow: { label: string; wild: boolean }): string {
  if (dow.label === 'Weekdays') return 'on weekdays';
  if (dow.label === 'Weekends') return 'on weekends';
  return `on ${dow.label}`;
}

/** Formats common 5-field cron expressions in plain English, falling back to the raw string. */
export function describeCron(expression: string): string {
  const parts = expression.trim().split(/\s+/);
  if (parts.length !== 5) return expression;
  const [minField, hourField, domField, monthField, dowField] = parts;
  if (domField !== '*' || monthField !== '*') return parts.join(' ');

  const dow = parseDowSet(dowField);
  if (!dow) return parts.join(' ');

  const minute = parseIntInRange(minField, 0, 59);
  const hour = parseIntInRange(hourField, 0, 23);
  if (minute !== null && hour !== null) {
    return `${dow.label} at ${formatTime(hour, minute)}`;
  }

  const minStep = stepValue(minField, 59);
  if (minStep !== null) {
    const unit = minStep === 1 ? 'Every minute' : `Every ${minStep} min`;
    if (hourField === '*') {
      return dow.wild ? unit : `${unit}, ${daySuffix(dow)}`;
    }
    const rangeMatch = /^(\d+)-(\d+)$/.exec(hourField);
    if (rangeMatch) {
      const h1 = parseIntInRange(rangeMatch[1], 0, 23);
      const h2 = parseIntInRange(rangeMatch[2], 0, 23);
      if (h1 !== null && h2 !== null && h1 < h2) {
        const span = `${formatHour(h1)}–${formatHour(h2)}`;
        return dow.wild ? `${unit}, ${span}` : `${unit}, ${span} ${daySuffix(dow)}`;
      }
    }
  }

  const hourStep = minField === '0' ? stepValue(hourField, 23) : null;
  if (hourStep !== null) {
    const unit = hourStep === 1 ? 'Every hour' : `Every ${hourStep} hours`;
    return dow.wild ? unit : `${unit}, ${daySuffix(dow)}`;
  }

  return parts.join(' ');
}
