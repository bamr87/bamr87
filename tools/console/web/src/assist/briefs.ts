// Which console page's brief applies where: the same rule as tools/console/assist_briefs.py brief_for, so the
// questions the dock offers are the questions of the page whose brief the session's prompt carries.
import type { AssistBrief } from '../api/types';

/** The brief whose path is the longest whole-segment prefix of `path`, or null (the profile, the home page). */
export function briefFor(path: string, briefs: AssistBrief[] | undefined): AssistBrief | null {
  const clean = path.split(/[?#]/, 1)[0].replace(/\/+$/, '') || '/';
  let best: AssistBrief | null = null;
  let length = -1;
  for (const b of briefs ?? []) {
    for (const p of b.paths) {
      if ((clean === p || clean.startsWith(`${p}/`)) && p.length > length) {
        best = b;
        length = p.length;
      }
    }
  }
  return best;
}

/** The question a pull request's drawer hands the assistant: why it is red, or what is left before it merges. */
export function prQuestion(key: string, failing: string[]): string {
  return failing.length
    ? `Why does ${key} fail ${failing.slice(0, 3).join(', ')}? Is it this pull request's own change or its base, and what is the one fix?`
    : `What is left before ${key} merges, who moves each item, and is anything in its diff risky?`;
}

/** The question a finished job's page hands the assistant. */
export function jobQuestion(id: string, op: string, status: string): string {
  return status === 'succeeded'
    ? `What did job ${id} (${op}) do, and is there anything in its log I should act on?`
    : `Why did job ${id} (${op}) end ${status}, and what would fix it?`;
}
