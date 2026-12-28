// The rules Lanes.tsx draws by: how dark a cell is, which cells the axis names, and what a lane says in words.
import type { ObserveCells } from '../api/observeTypes';
import { fmt } from '../lib/format';

/** 0 for nothing, then four steps on a square-root scale: one busy hour does not flatten every other to nothing. */
export const levelOf = (n: number, max: number): number =>
  n <= 0 ? 0 : Math.min(4, Math.max(1, Math.ceil(4 * Math.sqrt(n / Math.max(1, max)))));

const at = (cells: ObserveCells, i: number) => new Date(cells.start_ms + i * cells.bucket_s * 1000);
const say = (d: Date, o: Intl.DateTimeFormatOptions) => d.toLocaleString(undefined, o);
const DAY = 86_400;

/** The stretch of time a cell covers: a day, or from one time to another. */
export function cellSpan(cells: ObserveCells, i: number): string {
  const from = at(cells, i);
  if (cells.bucket_s >= DAY) return say(from, { month: 'short', day: 'numeric' });
  const day = say(from, { month: 'short', day: 'numeric' });
  const time: Intl.DateTimeFormatOptions = { hour: 'numeric', minute: '2-digit' };
  return `${day}, ${say(from, time)} to ${say(at(cells, i + 1), time)}`;
}

/** The cells the axis names: the first of each quarter hour, quarter day or day, or every fifth day. */
export function axisTicks(cells: ObserveCells): { i: number; label: string }[] {
  const { bucket_s: size, buckets } = cells;
  const mark = (d: Date, i: number): number => {
    if (size >= DAY) return Math.floor((i + 4) / 5);
    if (size > 3600) return d.getDate();
    if (size > 300) return Math.floor(d.getHours() / 6);
    return Math.floor(d.getMinutes() / 15);
  };
  const label = (d: Date): string => {
    if (size >= DAY) return say(d, { month: 'short', day: 'numeric' });
    if (size > 3600) return say(d, { weekday: 'short', day: 'numeric' });
    if (size > 300)
      return d.getHours() < 6
        ? say(d, { weekday: 'short', day: 'numeric' })
        : say(d, { hour: 'numeric' });
    return say(d, { hour: 'numeric', minute: '2-digit' });
  };
  const out: { i: number; label: string }[] = [];
  for (let i = 1; i < buckets; i++)
    if (mark(at(cells, i), i) !== mark(at(cells, i - 1), i - 1))
      out.push({ i, label: label(at(cells, i)) });
  // A name needs room to its right, or it leaves the axis.
  return out.filter((t) => t.i <= buckets - Math.ceil(buckets / 12));
}

export function laneLabel(
  row: { name: string; steps: number[]; asked?: number[] },
  cells: ObserveCells
): string {
  const total = row.steps.reduce((a, b) => a + b, 0);
  if (!total) return `${row.name}: no prompts or tool calls`;
  const peak = row.steps.indexOf(Math.max(...row.steps));
  return `${row.name}: ${fmt(total)} prompts and tool calls, most in ${cellSpan(cells, peak)} (${fmt(row.steps[peak])})${row.asked?.length ? ', with an ask open for part of it' : ''}`;
}
