import { describeCron } from './format-cron';

describe('describeCron', () => {
  it('formats common daily, weekday, and weekend times', () => {
    expect(describeCron('0 7 * * *')).toBe('Every day at 7:00 AM');
    expect(describeCron('30 20 * * 1-5')).toBe('Weekdays at 8:30 PM');
    expect(describeCron('0 9 * * 0,6')).toBe('Weekends at 9:00 AM');
    expect(describeCron('0 12 * * 0')).toBe('Sundays at 12:00 PM');
  });

  it('formats minute and hour intervals', () => {
    expect(describeCron('*/15 * * * *')).toBe('Every 15 min');
    expect(describeCron('*/10 7-9 * * 1-5')).toBe('Every 10 min, 7 AM–9 AM on weekdays');
    expect(describeCron('0 */2 * * *')).toBe('Every 2 hours');
  });

  it('falls back to the expression for complex schedules', () => {
    expect(describeCron('15 8 1 * *')).toBe('15 8 1 * *');
  });
});
