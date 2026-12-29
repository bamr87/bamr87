// The site's information architecture: nine sections, each a group of pages.
// The first is the profile — what a visitor to the public site came for — and
// the other eight are the console. keys v1's 1–9 jump to a section, ] / [ step
// through the pages in this order — the same keys that move between tabs in
// the terminal dash.
import {
  IconActivity, IconAppWindow, IconApps, IconBook, IconBox, IconDeviceDesktop, IconBrandGithub, IconBrandDocker, IconBriefcase, IconCalendarTime, IconChartBar, IconChartHistogram, IconCoin,
  IconFileText, IconGauge, IconGitBranch, IconGitPullRequest, IconHeartbeat, IconHome, IconInbox, IconKey, IconLayoutBoardSplit, IconLayoutGrid, IconLayoutKanban, IconListCheck, IconMicroscope, IconListDetails, IconLogs,
  IconMail, IconMicrophone, IconPencil, IconPlayerPlay, IconPlugConnected, IconReceipt, IconRepeat, IconRoute, IconRoadSign, IconSearch, IconServer2, IconSettings,
  IconTerminal2, IconToggleRight, IconTool, IconTools, IconTopologyStar3, IconUser, IconUsersGroup, IconFlask, IconCube, IconSparkles, IconBolt, IconStar, IconTag, IconRobot, IconSchool, IconAffiliate, IconChartTreemap, type Icon,
} from '@tabler/icons-react';

import { BASENAME } from './api/backend';
import { to } from './lib/links';

/** window.location.pathname without the base path (the router's own view of it). */
export const appPath = (path: string): string => (BASENAME && path.startsWith(BASENAME) ? path.slice(BASENAME.length) || '/' : path);

/** The long-form pages under pages/profile/, each at /<slug>. */
export const PROFILE_PAGES = ['about', 'experience', 'services', 'contact'] as const;

export interface NavItem {
  label: string;
  to: string;
  icon: Icon;
  hint?: string;
  /** Also active for these path prefixes (drill-downs). */
  match?: string[];
  exact?: boolean;
}

export interface NavSection {
  label: string;
  items: NavItem[];
}

export const NAV: NavSection[] = [
  {
    label: 'Profile',
    items: [
      { label: 'Home', to: to.home(), icon: IconHome, exact: true, hint: 'who, what the fleet looks like, what the site is for' },
      { label: 'About', to: '/about', icon: IconUser, hint: 'background and stack' },
      { label: 'Experience', to: '/experience', icon: IconBriefcase, hint: '15+ years across ERP, finance systems and engineering' },
      { label: 'Portfolio', to: '/portfolio', icon: IconLayoutGrid, hint: 'every project, featured first' },
      { label: 'Demo', to: '/demo', icon: IconPlayerPlay, hint: 'the whole hub shown end to end: every feature and foundation, recorded in a sandbox' },
      { label: 'Writing', to: '/blog', icon: IconPencil, hint: 'posts' },
      { label: 'Services', to: '/services', icon: IconTool, hint: 'consulting' },
      { label: 'Contact', to: '/contact', icon: IconMail, hint: 'get in touch' },
    ],
  },
  { label: 'Overview', items: [{ label: 'Overview', to: '/overview', icon: IconGauge, hint: 'attention, KPIs, signal freshness' }] },
  {
    label: 'Fleet',
    items: [
      { label: 'Projects', to: '/projects', icon: IconAppWindow, hint: 'every registry project — the TUI’s Apps view' },
      { label: 'Desktop', to: to.desktop(), icon: IconDeviceDesktop, exact: to.desktop() === '/', hint: 'the bashOS desktop: an icon per app, each in a window with the same controls' },
      { label: 'Apps', to: '/apps', icon: IconApps, hint: 'every fleet frontend, opened here: the live site or a local stack' },
      { label: 'Inbox', to: '/inbox', icon: IconInbox, hint: 'flagged issues, PRs and failing workflows' },
      { label: 'PR queue', to: '/prs', icon: IconGitPullRequest, hint: 'every open pull request, who moves it next, and bulk actions an agent carries out once you confirm' },
      { label: 'Releases', to: '/releases', icon: IconTag, hint: 'every pending release, change by change: the version, the highlights and what an agent says about shipping it' },
      { label: 'Stars', to: '/stars', icon: IconStar, hint: 'the open-source radar: your GitHub stars sorted and categorised, what is trending, what is like each fleet project, what to review' },
      { label: 'Roadmap', to: '/roadmap', icon: IconRoadSign, hint: 'feature specs across the fleet' },
      { label: 'Features', to: '/features', icon: IconListCheck, hint: 'what each repo does and what proves it' },
      { label: 'Engagements', to: '/engagements', icon: IconReceipt, hint: 'projects as clients: estimates and actuals' },
      { label: 'GitHub', to: '/github', icon: IconBrandGithub, hint: 'connect through the OAuth App; manage issues, runs and workflows' },
      { label: 'GitHub Projects', to: '/gh-projects', icon: IconLayoutBoardSplit, hint: 'Projects (v2) across every owner: a table, or a board by Status — read-only' },
      { label: 'Containers', to: '/containers', icon: IconBrandDocker, hint: 'containers on every Docker host' },
      { label: 'Nodes', to: '/nodes', icon: IconServer2, hint: 'where hub workloads run: each node’s role, on/off state, reachability, capacity and placed services' },
      { label: 'Models', to: '/models', icon: IconCube, hint: 'the Hugging Face model plane: every pinned open-weight model, what the node holds and serves, each repo’s profile, the account’s collections' },
      { label: 'Space map', to: '/space', icon: IconChartTreemap, hint: 'what every repo holds, drawn by size, type and folder, and what is worth cleaning up: heavy images, copies, build output, crowded folders' },
    ],
  },
  {
    label: 'Harnesses',
    items: [
      { label: 'Agents', to: '/agents', icon: IconRobot, hint: 'every loop: schedule, switches, agents, caps and every setting, in one record' },
      { label: 'Inventory', to: '/harnesses', icon: IconTopologyStar3, exact: true, hint: 'every AI workflow, graded against the harness standard' },
      { label: 'Health', to: '/harnesses/health', icon: IconHeartbeat, hint: 'trip wires and the six-layer scorecard' },
      { label: 'Schedules', to: '/schedules', icon: IconCalendarTime, hint: 'crons, caps and collisions' },
      { label: 'Loops', to: '/loops', icon: IconRepeat, hint: 'the control-plane loops' },
      { label: 'Switches', to: to.switches(), icon: IconToggleRight, hint: 'every loop’s kill switch, live vs _data/fleet.yml: drift, holds, and a flip previewed with a reason, then confirmed' },
      { label: 'Workflows', to: '/workflows', icon: IconGitBranch, hint: 'every hub workflow and action: standards, failures, retirement, design' },
      { label: 'Work board', to: '/work', icon: IconLayoutKanban, hint: 'every open item in the order the loops take it — drag to reprioritise' },
      { label: 'Sprints', to: '/sprints', icon: IconBolt, hint: 'the live expedite-sprint record: gates, phase, spend vs cap, trip wires, retro' },
      { label: 'Deep dive', to: '/deep-dive', icon: IconMicroscope, hint: 'one repo a day, every repo once per cycle' },
      { label: 'Refine', to: '/refine', icon: IconFlask, hint: 'the harness itself: surface check, Propose–Probe–Compose plans, evidence, the experience library, the review queue' },
      { label: 'Learning', to: '/learning', icon: IconSchool, hint: 'outcome learning, shadow only: what became of each loop’s output, landing estimates, the plan and the replay test' },
      { label: 'Graph', to: '/graph', icon: IconAffiliate, hint: 'the fleet graph, drawn: a node, what it impacts and needs, a path, the parity check, and the workbench (report, diff, export)' },
    ],
  },
  {
    label: 'Spend',
    items: [
      { label: 'Costs', to: '/costs', icon: IconCoin, hint: 'Claude spend and Actions minutes vs budget' },
      { label: 'Live activity', to: '/live', icon: IconHeartbeat, hint: 'sessions, jobs, spend, health and deep-dive — pushed every 5 s' },
      { label: 'Agent activity', to: '/activity', icon: IconActivity, hint: 'local sessions + CI agent runs, from the lake' },
      { label: 'Agent sessions', to: '/activity/live', icon: IconUsersGroup, hint: 'every agent session as it runs: what it is, where, its state, subagents and spend' },
      { label: 'Agent fleet', to: '/activity/fleet', icon: IconChartHistogram, hint: 'all agent sessions together: activity by repo, who waits on you, where time goes, slow tools, failures and cost' },
    ],
  },
  {
    label: 'Observe',
    items: [
      { label: 'Traces', to: '/observe/traces', icon: IconRoute, hint: 'the data lake and Phoenix' },
      { label: 'Lines', to: '/observe/lines', icon: IconListDetails, hint: 'every workflow with provenance and kill switch' },
      { label: 'Logs', to: '/observe/logs', icon: IconLogs, hint: 'Kibana over the log plane' },
      { label: 'Metrics', to: '/observe/metrics', icon: IconChartBar, hint: 'Grafana' },
      { label: 'xe', to: '/xe', icon: IconServer2, hint: 'this machine metered like AWS, Azure and GCP, and local tokens against Anthropic, OpenAI and xAI' },
      { label: 'Code index', to: '/observe/index', icon: IconSearch, hint: 'semantic search over the worktree' },
    ],
  },
  {
    label: 'Content',
    items: [
      { label: 'Content sites', to: '/content', icon: IconFileText, hint: 'the content atlas + editorial plan' },
      { label: 'Voices', to: '/voices', icon: IconMicrophone, hint: 'the fleet voice model (voices/v1): edit, preview, file as a draft PR' },
    ],
  },
  {
    label: 'Operate',
    items: [
      { label: 'Jobs', to: '/jobs', icon: IconBox, hint: 'every job, live logs' },
      { label: 'Operations', to: '/ops', icon: IconPlayerPlay, hint: 'the allowlisted operations' },
      { label: 'Toolbox', to: '/toolbox', icon: IconTools, hint: 'scripts, skills and kits the hub provides' },
      { label: 'Docs', to: '/documentation', icon: IconBook, hint: 'every hub document — guides, standards, decisions, amendments — read here, with links that stay in the page' },
      { label: 'Terminal', to: '/terminal', icon: IconTerminal2, hint: 'the terminal dash, in the page' },
      { label: 'Assist', to: '/assist', icon: IconSparkles, hint: 'ask the assistant; it reads the fleet through the MCP server, and docks beside any page from the header' },
      { label: 'LangChain', to: '/langchain', icon: IconRobot, hint: 'the local LangChain agent: a LangGraph agent on the node\'s pinned model, $0 metered' },
    ],
  },
  {
    label: 'Settings',
    items: [
      { label: 'Config', to: '/config', icon: IconSettings, hint: '_data/fleet.yml, block by block' },
      { label: 'Credentials', to: '/auth', icon: IconKey, hint: 'tokens, gh login, rotation' },
      { label: 'Connect', to: '/connect', icon: IconPlugConnected, hint: 'give the public page GitHub, or a running console' },
    ],
  },
];

export const FLAT: NavItem[] = NAV.flatMap((s) => s.items);

export function isActive(item: NavItem, path: string): boolean {
  if (item.exact) return path === item.to || path === `${item.to}/`;
  return path === item.to || path.startsWith(`${item.to}/`) || (item.match ?? []).some((m) => path.startsWith(m));
}

export function activeIndex(path: string): number {
  // Longest match wins, so /harnesses/health is Health, not Inventory.
  let best = -1;
  let len = -1;
  FLAT.forEach((it, i) => {
    if (isActive(it, path) && it.to.length > len) {
      best = i;
      len = it.to.length;
    }
  });
  return best;
}
