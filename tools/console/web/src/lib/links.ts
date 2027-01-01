// Every place a thing can be opened, in one module, so a repo name, an
// operation or a job links the same way from every page (drill-down first,
// GitHub second).

import { FRONT_DOOR } from '../api/backend';

const HUB = 'bamr87/bamr87';
const enc = encodeURIComponent;
// Where the desktop is the front door, it and the profile Home trade places.
const DESKTOP_FIRST = FRONT_DOOR === 'desktop';

/** True on the bashOS desktop, wherever this build puts it (`/desktop` always answers). */
export const onDesktop = (pathname: string): boolean =>
  pathname === '/desktop' || pathname.startsWith('/desktop/') || (DESKTOP_FIRST && pathname === '/');

export const to = {
  home: () => (DESKTOP_FIRST ? '/home' : '/'),
  capacity: () => '/overview?factory=capacity',
  overview: () => '/overview',
  page: (slug: string) => `/${enc(slug)}`,
  portfolio: (category?: string) => `/portfolio${category ? `?category=${enc(category)}` : ''}`,
  blog: () => '/blog',
  post: (slug: string) => `/blog/${enc(slug)}`,
  /** The demo, or one of its stops. */
  demo: (stop?: string) => `/demo${stop ? `/${enc(stop)}` : ''}`,
  roadmap: (project?: string) => `/roadmap${project ? `?q=${enc(project)}` : ''}`,
  work: (f: { view?: 'board' | 'priority' | 'flow'; repo?: string; kind?: string; item?: string } = {}) => {
    const qs = new URLSearchParams();
    if (f.view && f.view !== 'board') qs.set('view', f.view);
    if (f.repo) qs.set('repo', f.repo);
    if (f.kind) qs.set('kind', f.kind);
    if (f.item) qs.set('item', f.item);
    const s = qs.toString();
    return `/work${s ? `?${s}` : ''}`;
  },
  sprints: (slug?: string) => `/sprints${slug ? `?sprint=${enc(slug)}` : ''}`,
  features: () => '/features',
  engagements: () => '/engagements',
  toolbox: () => '/toolbox',
  /** The hub's docs; `q` filters the index. */
  docs: (q?: string) => `/documentation${q ? `?q=${enc(q)}` : ''}`,
  /** One hub document by its address (its path without .md), e.g. docs/HARNESS-OPS. */
  doc: (address: string, hash = '') => `/documentation/${address.split('/').map(enc).join('/')}${hash}`,
  connect: () => '/connect',
  projects: () => '/projects',
  project: (name: string, tab?: string) => `/projects/${enc(name)}${tab ? `?tab=${enc(tab)}` : ''}`,
  desktop: () => (DESKTOP_FIRST ? '/' : '/desktop'),
  apps: () => '/apps',
  app: (id: string, f: { target?: string; path?: string; device?: string } = {}) => {
    const qs = new URLSearchParams();
    if (f.target && f.target !== 'live') qs.set('target', f.target);
    if (f.device) qs.set('device', f.device);
    if (f.path) qs.set('path', f.path);
    const s = qs.toString();
    return `/apps/${enc(id)}${s ? `?${s}` : ''}`;
  },
  inbox: (kind?: string) => `/inbox${kind ? `?kind=${enc(kind)}` : ''}`,
  /** The PR queue; with a filter it opens the table on those rows (`group` is a decision group's id). */
  prs: (f: { view?: 'all' | 'plans'; group?: string; kind?: string; who?: string; pr?: string } = {}) => {
    const qs = new URLSearchParams();
    const filtered = Boolean(f.group || f.kind || f.who);
    if (f.view || filtered) qs.set('view', f.view ?? 'all');
    for (const k of ['group', 'kind', 'who', 'pr'] as const) if (f[k]) qs.set(k, f[k]!);
    const q = qs.toString();
    return `/prs${q ? `?${q}` : ''}`;
  },
  /** The release notes; `show` narrows them (to_review, ship, check, hold, flagged). */
  releases: (show?: string) => `/releases${show ? `?show=${enc(show)}` : ''}`,
  containers: () => '/containers',
  nodes: () => '/nodes',
  /** The model plane; `tab` is models, repos, runtimes or account. */
  models: (tab?: string) => `/models${tab ? `?tab=${enc(tab)}` : ''}`,
  /** The space map: the fleet, or one repository opened on a tab, a folder, a file or a finding. */
  space: (
    repo?: string,
    f: {
      tab?: string;
      path?: string;
      file?: string;
      type?: string;
      rule?: string;
      colour?: string;
    } = {}
  ) => {
    if (!repo) return '/space';
    const qs = new URLSearchParams();
    for (const [k, v] of Object.entries(f)) if (v && !(k === 'tab' && v === 'map')) qs.set(k, v);
    const s = qs.toString();
    return `/space/${enc(repo)}${s ? `?${s}` : ''}`;
  },
  ghProjects: (f: { project?: string; view?: 'table' | 'board' } = {}) => {
    const qs = new URLSearchParams();
    if (f.project) qs.set('project', f.project);
    if (f.view && f.view !== 'table') qs.set('view', f.view);
    const s = qs.toString();
    return `/gh-projects${s ? `?${s}` : ''}`;
  },
  harnesses: (filter?: 'gaps') => `/harnesses${filter ? `?view=${filter}` : ''}`,
  health: () => '/harnesses/health',
  schedules: (repo?: string) => `/schedules${repo ? `?q=${enc(repo)}` : ''}`,
  loops: () => '/loops',
  /** Every loop the hub runs, one record each (the loop index). */
  agents: () => '/agents',
  /** One loop's record; `tab` opens one of its tabs (overview is the default, so it is left out). */
  agent: (id: string, tab?: string) => `/agents/${enc(id)}${tab && tab !== 'overview' ? `?tab=${enc(tab)}` : ''}`,
  learning: (loop?: string) => `/learning${loop ? `?loop=${enc(loop)}` : ''}`,
  graph: (node?: string) => `/graph${node ? `?node=${enc(node)}` : ''}`,
  /** The graph page on one tab: `check`, or the workbench with one action chosen. */
  graphTool: (act: string) =>
    act === 'check' ? '/graph?tab=check' : `/graph?tab=workbench&act=${enc(act)}`,
  switches: () => '/switches',
  workflows: (tab?: string, q?: string) => {
    const qs = new URLSearchParams();
    if (tab) qs.set('tab', tab);
    if (q) qs.set('q', q);
    const s = qs.toString();
    return `/workflows${s ? `?${s}` : ''}`;
  },
  workflow: (id: string) => `/workflows/${enc(id)}`,
  action: (id: string) => `/workflows/actions/${id.split('/').map(enc).join('/')}`,
  loop: (id: string) => `/loops/${enc(id)}`,
  refine: (tab?: string, q?: Record<string, string>) => {
    const qs = new URLSearchParams(q ?? {});
    if (tab) qs.set('tab', tab);
    const s = qs.toString();
    return `/refine${s ? `?${s}` : ''}`;
  },
  assist: (q?: string) => `/assist${q ? `?q=${enc(q)}` : ''}`,
  langchain: (c?: string) => `/langchain${c ? `?c=${enc(c)}` : ''}`,
  costs: () => '/costs',
  activity: () => '/activity',
  /** The live agent sessions (filtered, for a drill-down), or one session's card. */
  agentSessions: (q?: Record<string, string>) => {
    const s = new URLSearchParams(q ?? {}).toString();
    return `/activity/live${s ? `?${s}` : ''}`;
  },
  agentFleet: () => '/activity/fleet',
  agentSession: (id: string) => `/activity/live/${enc(id)}`,
  observe: (pane: 'logs' | 'metrics' | 'traces' | 'lines' | 'index') => `/observe/${pane}`,
  content: () => '/content',
  site: (name: string) => `/content/${enc(name)}`,
  voices: () => '/voices',
  jobs: () => '/jobs',
  job: (id: string) => `/jobs/${enc(id)}`,
  ops: () => '/ops',
  op: (id: string, params?: Record<string, unknown>) =>
    `/ops/${enc(id)}${params && Object.keys(params).length ? `?params=${enc(JSON.stringify(params))}` : ''}`,
  terminal: () => '/terminal',
  config: (section?: string) => `/config${section ? `/${enc(section)}` : ''}`,
  auth: () => '/auth',
  github: () => '/github',
  ghRepo: (nwo: string, tab?: string) => `/github/${nwo}${tab ? `?tab=${enc(tab)}` : ''}`,
};

export const gh = {
  repo: (nwo: string) => `https://github.com/${nwo}`,
  hubFile: (path: string, line?: number | null) => `https://github.com/${HUB}/blob/main/${path}${line ? `#L${line}` : ''}`,
  workflow: (nwo: string, path: string) => `https://github.com/${nwo}/blob/HEAD/${path}`,
  workflowRuns: (nwo: string, file: string) => `https://github.com/${nwo}/actions/workflows/${file.replace(/^.*\//, '')}`,
  hubWorkflowRuns: (wf: string) => `https://github.com/${HUB}/actions/workflows/${wf}.yml`,
};

/** A source file in _data/ → the page that renders it and the operation that refreshes it. */
export const SOURCE_HOME: Record<string, { page: string; label: string; op?: string }> = {
  harness_registry: { page: '/harnesses', label: 'Harness inventory', op: 'harnesses-offline' },
  harness_health: { page: '/harnesses/health', label: 'Harness health', op: 'harness' },
  fleet_triage: { page: '/inbox', label: 'Inbox', op: 'triage' },
  issue_pipeline: { page: '/loops/issue_pipeline', label: 'Issue pipeline', op: 'issues' },
  token_rotation: { page: '/auth', label: 'Credentials', op: 'secrets-plan' },
  actions_usage: { page: '/costs', label: 'Costs', op: 'actions' },
  ai_usage: { page: '/costs', label: 'Costs', op: 'ai-usage' },
  engagements: { page: '/projects', label: 'Projects' },
  stars: { page: '/stars', label: 'Stars', op: 'stars-refresh' },
};
