import { StateCondition, StateConditionOp } from '../core/models';

const OP_TEXT: Record<Exclude<StateConditionOp, 'exists' | 'truthy'>, string> = {
  eq: 'is',
  ne: 'is not',
  gt: 'is above',
  gte: 'is at least',
  lt: 'is below',
  lte: 'is at most',
  in: 'is one of',
  within: 'is within the last',
  older_than: 'is older than',
};

function formatHHMM(text: string): string {
  const match = /^([01]?\d|2[0-3]):([0-5]\d)$/.exec(text);
  if (!match) return text;
  const hour = Number(match[1]);
  const minute = match[2];
  const period = hour < 12 ? 'AM' : 'PM';
  const h12 = hour % 12 || 12;
  return `${h12}:${minute} ${period}`;
}

function isGroup(when: StateCondition): boolean {
  return 'all' in when || 'any' in when;
}

function nested(when: StateCondition): string {
  const text = describeCondition(when);
  return isGroup(when) ? `(${text})` : text;
}

/** Formats any StateCondition (leaf, time_between, or compound) into readable English. */
export function describeCondition(when: StateCondition): string {
  if ('all' in when) {
    return when.all.map(nested).join(' and ');
  }
  if ('any' in when) {
    return when.any.map(nested).join(' or ');
  }
  if ('not' in when) {
    return `not ${nested(when.not)}`;
  }
  if (when.op === 'time_between') {
    return `time is between ${formatHHMM(when.value[0])} and ${formatHHMM(when.value[1])}`;
  }
  const target = when.path ? `${when.key}.${when.path}` : when.key;
  if (when.op === 'exists') return `${target} has a value`;
  if (when.op === 'truthy') return `${target} is on`;
  const value =
    when.op === 'in' && Array.isArray(when.value) ? when.value.join(', ') : String(when.value);
  return `${target} ${OP_TEXT[when.op]} ${value}`;
}
