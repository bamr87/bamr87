// lanesView.ts holds what a lane says: any activity is visible, the axis names boundaries and never runs off
// the end, and a screen reader hears the total, the busiest time and an open ask.
import { describe, expect, it } from 'vitest';
import { axisTicks, cellSpan, laneLabel, levelOf } from './lanesView';

const cells = (from: Date, bucket_s: number, buckets: number) => ({
  start: from.toISOString(),
  start_ms: from.getTime(),
  bucket_s,
  buckets,
});
// Local times, as the page shows them: no test here depends on the machine's zone.
const week = cells(new Date(2026, 11, 18, 12), 4 * 3600, 43);
const day = cells(new Date(2026, 11, 24, 13, 30), 1800, 49);
const hour = cells(new Date(2026, 11, 25, 12, 36), 120, 31);
const month = cells(new Date(2026, 10, 25), 86_400, 31);

describe('levels', () => {
  it('shows one step beside a thousand, and nothing for nothing', () => {
    expect(levelOf(0, 1000)).toBe(0);
    expect(levelOf(1, 1000)).toBe(1);
    expect(levelOf(1000, 1000)).toBe(4);
  });

  it('never goes down as the count goes up', () => {
    const levels = Array.from({ length: 101 }, (_, n) => levelOf(n, 100));
    expect(levels).toEqual([...levels].sort((a, b) => a - b));
  });
});

describe('the axis', () => {
  it('names each day of a week at its first cell, today included', () => {
    const at = axisTicks(week).map((t) => new Date(week.start_ms + t.i * week.bucket_s * 1000));
    expect(at.map((d) => d.getDate())).toEqual([19, 20, 21, 22, 23, 24, 25]);
    expect(at.every((d) => d.getHours() === 0)).toBe(true);
  });

  it('names each quarter of a day, and each quarter of an hour', () => {
    const hours = axisTicks(day).map((t) => new Date(day.start_ms + t.i * 1_800_000).getHours());
    expect(hours).toEqual([18, 0, 6]);
    const minutes = axisTicks(hour).map((t) => new Date(hour.start_ms + t.i * 120_000));
    expect(minutes.map((d) => Math.floor(d.getMinutes() / 15))).toEqual([3, 0, 1, 2]);
  });

  it('leaves room for the last name on every window', () => {
    for (const c of [week, day, hour, month]) {
      const ticks = axisTicks(c);
      expect(ticks.length).toBeGreaterThan(1);
      expect(ticks.length).toBeLessThan(9);
      expect(ticks[ticks.length - 1].i).toBeLessThanOrEqual(c.buckets - c.buckets / 12);
    }
  });
});

describe('words', () => {
  it('says the total, the busiest cell and an open ask', () => {
    const steps = Array<number>(43).fill(0);
    steps[2] = 1200;
    steps[9] = 34;
    const said = laneLabel({ name: 'bamr87', steps, asked: [2] }, week);
    expect(said).toContain('bamr87: 1,234 prompts and tool calls');
    expect(said).toContain(`${cellSpan(week, 2)} (1,200)`);
    expect(said).toContain('ask open');
    expect(laneLabel({ name: 'x', steps: [0, 0] }, week)).toBe('x: no prompts or tool calls');
  });

  it('gives a day as its date and a shorter cell as from and to', () => {
    expect(cellSpan(month, 0)).toBe(
      new Date(2026, 10, 25).toLocaleString(undefined, { month: 'short', day: 'numeric' })
    );
    expect(cellSpan(week, 0)).toContain(' to ');
  });
});
