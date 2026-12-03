import { describeCondition } from './format-condition';

describe('describeCondition', () => {
  it('formats leaf conditions', () => {
    expect(describeCondition({ key: 'weather.rain', op: 'truthy' })).toBe('weather.rain is on');
    expect(describeCondition({ key: 'temp', op: 'gte', value: 70 })).toBe('temp is at least 70');
    expect(describeCondition({ key: 'temp', op: 'lte', value: 32 })).toBe('temp is at most 32');
    expect(describeCondition({ key: 'time.weekday', op: 'in', value: [0, 1, 2, 3, 4] })).toBe(
      'time.weekday is one of 0, 1, 2, 3, 4',
    );
  });

  it('formats time_between and compound conditions', () => {
    expect(describeCondition({ op: 'time_between', value: ['07:00', '09:00'] })).toBe(
      'time is between 7:00 AM and 9:00 AM',
    );
    expect(
      describeCondition({
        all: [
          { key: 'time.weekday', op: 'in', value: [0, 1, 2, 3, 4] },
          { op: 'time_between', value: ['22:00', '06:00'] },
          { not: { key: 'vacation', op: 'truthy' } },
        ],
      }),
    ).toBe('time.weekday is one of 0, 1, 2, 3, 4 and time is between 10:00 PM and 6:00 AM and not vacation is on');
  });
});
