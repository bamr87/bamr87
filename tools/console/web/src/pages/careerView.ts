// What the interactive profile pages compute, apart from how they draw it: the
// role filters, where a skill was used, which services answer a problem, the
// message a visitor composes, and a long-form page cut into slides.
import type { Career, CareerRole, CareerService } from '../api/careerTypes';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** `2022-01` → `Jan 2022`. Read from the text, so no time zone can move it. */
export function month(ym: string): string {
  const [y, m] = ym.split('-');
  return `${MONTHS[Number(m) - 1] ?? ''} ${y}`.trim();
}

export const span = (r: CareerRole): string =>
  `${month(r.start)} – ${r.end ? month(r.end) : 'present'}`;

export const engagements = (r: CareerRole): number =>
  Object.values(r.projects ?? {}).reduce((n, v) => n + v, 0);

/** Roles that did `theme` work and used `system`; with a theme, each keeps only its highlights on it. */
export function filterRoles(
  roles: CareerRole[],
  theme: string | null,
  system: string | null
): CareerRole[] {
  return roles
    .filter((r) => !system || r.systems.includes(system))
    .map((r) => (theme ? { ...r, highlights: r.highlights.filter((h) => h.theme === theme) } : r))
    .filter((r) => !theme || r.highlights.length > 0);
}

/** Engagements by theme across every role, most first. */
export function byTheme(career: Career): { id: string; label: string; count: number }[] {
  return Object.entries(career.themes)
    .map(([id, label]) => ({
      id,
      label,
      count: career.roles.reduce((n, r) => n + (r.projects?.[id] ?? 0), 0),
    }))
    .filter((t) => t.count > 0)
    .sort((a, b) => b.count - a.count);
}

/** Every system a role names, with the companies that used it, most used first. */
export function systemsOf(roles: CareerRole[]): { system: string; companies: string[] }[] {
  const seen = new Map<string, string[]>();
  for (const r of roles) {
    for (const s of r.systems) {
      const at = seen.get(s) ?? [];
      if (!at.includes(r.company)) at.push(r.company);
      seen.set(s, at);
    }
  }
  return [...seen]
    .map(([system, companies]) => ({ system, companies }))
    .sort((a, b) => b.companies.length - a.companies.length || a.system.localeCompare(b.system));
}

export const usedAt = (career: Career, skill: string) => ({
  roles: career.roles.filter((r) => r.systems.includes(skill)),
  projects: career.projects.filter((p) => p.tech.includes(skill)),
});

/** Skill groups whose items, or whose own name, match `q`; a group with no match is dropped. */
export function searchSkills(groups: Career['skills'], q: string): Career['skills'] {
  const needle = q.trim().toLowerCase();
  if (!needle) return groups;
  return groups
    .map((g) =>
      g.category.toLowerCase().includes(needle)
        ? g
        : { ...g, items: g.items.filter((i) => i.toLowerCase().includes(needle)) }
    )
    .filter((g) => g.items.length > 0);
}

/** The services that answer the picked problems, best first: a problem's first service counts double. */
export function matchServices(
  career: Career,
  picked: string[]
): { service: CareerService; because: string[] }[] {
  const score = new Map<string, { points: number; because: string[] }>();
  for (const p of career.problems) {
    if (!picked.includes(p.id)) continue;
    p.services.forEach((id, i) => {
      const at = score.get(id) ?? { points: 0, because: [] };
      at.points += i === 0 ? 2 : 1;
      at.because.push(p.text);
      score.set(id, at);
    });
  }
  return career.services
    .filter((s) => score.has(s.id))
    .map((service) => ({ service, ...score.get(service.id)! }))
    .sort((a, b) => b.points - a.points)
    .map(({ service, because }) => ({ service, because }));
}

export interface Draft {
  name: string;
  services: string[];
  systems: string;
  problem: string;
  timeline: string | null;
}

/** The email a draft becomes. Only what was filled in is written. */
export function composeMessage(greeting: string, d: Draft): { subject: string; body: string } {
  const lines = [greeting, ''];
  if (d.services.length) lines.push(`I'd like to talk about: ${d.services.join(', ')}.`, '');
  if (d.problem.trim()) lines.push('What matters most right now:', d.problem.trim(), '');
  if (d.systems.trim()) lines.push(`Systems we use: ${d.systems.trim()}`, '');
  if (d.timeline) lines.push(`Timeline: ${d.timeline}`, '');
  lines.push('Thanks,', d.name.trim());
  return {
    subject: d.services.length ? `Consulting: ${d.services.join(', ')}` : 'Consulting enquiry',
    body: lines.join('\n').trimEnd(),
  };
}

export const mailto = (address: string, m: { subject: string; body: string }): string =>
  `mailto:${address}?subject=${encodeURIComponent(m.subject)}&body=${encodeURIComponent(m.body.replace(/\n/g, '\r\n'))}`;

export interface Slide {
  title: string;
  markdown: string;
}

/** A long-form page as slides: one per `##`, with what comes before the first as the opening one, and a `##`
 *  section that has `###` parts as one slide per part. A `#` inside a code fence is code, never a heading. */
export function slidesOf(title: string, markdown: string): Slide[] {
  const out: Slide[] = [];
  let section = title;
  let cur: { title: string; lines: string[] } = { title, lines: [] };
  let fenced = false;
  const push = () => {
    const text = cur.lines
      .join('\n')
      .replace(/\n---\s*$/, '')
      .trim();
    if (text) out.push({ title: cur.title, markdown: text });
  };
  for (const line of markdown.split('\n')) {
    if (/^\s*(```|~~~)/.test(line)) fenced = !fenced;
    const h = fenced ? null : /^(##|###)\s+(.+)$/.exec(line);
    if (h) {
      push();
      if (h[1] === '##') section = h[2];
      cur = { title: h[1] === '##' ? section : `${section}: ${h[2]}`, lines: [] };
    } else cur.lines.push(line);
  }
  push();
  return out;
}
