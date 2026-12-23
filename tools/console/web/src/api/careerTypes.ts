// _data/career.yml (career/v1), served as /api/data/career: the facts behind
// the interactive About, Experience, Services and Contact pages.
export interface CareerHighlight {
  theme: string;
  text: string;
}
export interface CareerRole {
  id: string;
  company: string;
  title: string;
  /** YYYY-MM. */
  start: string;
  /** YYYY-MM; absent for a current role. */
  end?: string;
  industry: string;
  scope: string;
  location: string;
  summary: string;
  link?: string;
  /** Engagements the CV lists for the role, by theme. */
  projects?: Record<string, number>;
  systems: string[];
  highlights: CareerHighlight[];
}
export interface CareerProject {
  name: string;
  url: string;
  text: string;
  tech: string[];
}
export interface CareerService {
  id: string;
  title: string;
  text: string;
  does: string[];
  fit: string;
  platforms: string[];
  time: string;
}
export interface CareerProblem {
  id: string;
  text: string;
  services: string[];
}
export interface CareerCase {
  slug: string;
  title: string;
  services: string[];
  text: string;
}
export interface Career {
  schema: string;
  themes: Record<string, string>;
  roles: CareerRole[];
  path: { years: string; title: string; text: string; roles: string[] }[];
  principles: { title: string; text: string; practice: string }[];
  skills: { category: string; items: string[] }[];
  projects: CareerProject[];
  education: { degree: string; school: string; year: number; note?: string }[];
  services: CareerService[];
  problems: CareerProblem[];
  process: { title: string; text: string }[];
  cases: CareerCase[];
  faq: { q: string; a: string }[];
  copy: { about: string; outside: string; services: string; contact: string };
  contact: {
    greeting: string;
    site: string;
    issues: string;
    work: string;
    page: string;
    timelines: string[];
  };
}
