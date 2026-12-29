// Every console document as a TanStack Query hook. One cache for the page:
// the overview, a project drill-down and the command palette read the same
// /api/state without fetching it three times, and a finished job invalidates
// everything at once (see jobs/JobRunner.tsx).
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from './client';
import { STATIC } from './backend';
import { manifest } from './static';
import type {
  AppsDoc, AuthDoc, Capabilities, ProjectReadme, ConfigDoc, DockerView, FleetView, Job, LakeLine, LakeRun, Op,
  ProjectDetail, StateDoc, TuiStatus, Dict, GithubStatus, GhRepo, GhRepoDetail, GhAction, GhIssue,
  SiteIndex, SitePage, SitePost, GithubFleet, PullSpecs, WorkBoard, WorkItemDetail, WorkPlan,
  WorkflowAtlas, WorkflowHealth, Scaffold, DraftLint, RefineDoc, EvidenceDoc, TextFile, AssistDoc, AssistActivity, LangChainDoc, JobTail, PrQueue, PrDetail, PrPlans, NodesDoc, SprintsDoc, VoicesDoc,
  GhProjectsDoc, GhProjectItemsDoc, DecisionsDoc, StarsDoc,
} from './types';
import type { ObserveDetail, ObserveFlow, ObserveSessions, ObserveSummary } from './observeTypes';
import type { ReleaseNotes } from './releaseTypes';
import type { SwitchesDoc } from './switchTypes';
import type { SpaceFleetDoc, SpaceRepoDoc } from './spaceTypes';
import type { DocsIndex, HubDoc } from './docsTypes';
import type {
  GraphCheck,
  GraphDiff,
  GraphExport,
  GraphFind,
  GraphModules,
  GraphPath,
  GraphReport,
  GraphShow,
  GraphSummary,
  GraphWalk,
  LearnDoc,
  OrchestrationIndex,
  OrchestrationLoopDoc,
} from './orchestrationTypes';

const minute = 60_000;

/** The open-source radar: the committed _data/stars.json, whole (the page filters it in the browser). */
export const useStars = () => useQuery({ queryKey: ['stars'], queryFn: () => api<StarsDoc>('/api/stars'), staleTime: 5 * minute });

export const useStateDoc = () => useQuery({ queryKey: ['state'], queryFn: () => api<StateDoc>('/api/state'), staleTime: minute });
/** What waits on the maintainer, counts only (the decision index; docs/DECISION-INDEX.md). `refresh=never`:
 *  the front door never spends a GitHub read, the index refreshes on its own TTL. Never on the published page. */
export const useDecisionCounts = (enabled = true) =>
  useQuery({
    queryKey: ['decisions', 'counts'],
    enabled: enabled && !STATIC,
    queryFn: () => api<DecisionsDoc>('/api/decisions?limit=0&refresh=never'),
    staleTime: minute,
  });
export const useCaps = () => useQuery({ queryKey: ['caps'], queryFn: () => api<Capabilities>('/api/capabilities'), staleTime: 5 * minute });
export const useOps = () => useQuery({ queryKey: ['ops'], queryFn: () => api<Op[]>('/api/ops'), staleTime: Infinity });
export const useKeys = () =>
  useQuery({ queryKey: ['keys'], queryFn: () => api<{ key: string; dom: string; action: string; label: string; group: string; show: boolean }[]>('/api/keys'), staleTime: Infinity });

/** Jobs poll while one is running (here or in the terminal dash — one runtime). */
export const useJobs = (enabled = true) =>
  useQuery({
    queryKey: ['jobs'],
    enabled,
    queryFn: () => api<Job[]>('/api/jobs'),
    refetchInterval: (q) => ((q.state.data ?? []).some((j) => j.status === 'running' || j.status === 'queued') ? 2000 : 6000),
  });

export interface FleetQuery {
  q?: string;
  sort?: string;
  health?: string;
  repo?: string | null;
}
export const useFleet = (f: FleetQuery = {}) =>
  useQuery({
    queryKey: ['fleet', f],
    queryFn: () => {
      const qs = new URLSearchParams();
      if (f.q) qs.set('q', f.q);
      if (f.sort) qs.set('sort', f.sort);
      if (f.health) qs.set('health', f.health);
      if (f.repo) qs.set('repo', f.repo);
      return api<FleetView>(`/api/fleet?${qs}`);
    },
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });

/** The app launcher: every registry frontend with its live and local addresses. */
export const useApps = () => useQuery({ queryKey: ['apps'], queryFn: () => api<AppsDoc>('/api/apps'), staleTime: 5 * minute });

/**
 * Does this address answer from where the reader sits? A no-cors fetch
 * resolves for any HTTP response and rejects when nothing listens, which is
 * the question a frame asks: "answers", never "healthy". `pollMs` asks again
 * until it answers: for a stack that was just started, never for an idle one.
 */
export const useReach = (url: string | null | undefined, enabled = true, pollMs = 0) =>
  useQuery({
    queryKey: ['reach', url],
    enabled: Boolean(url) && enabled,
    staleTime: 30_000,
    retry: false,
    refetchInterval: (q) => (pollMs && q.state.data !== true ? pollMs : false),
    queryFn: async () => {
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 6000);
      try {
        await fetch(url as string, { mode: 'no-cors', cache: 'no-store', credentials: 'omit', signal: ctl.signal });
        return true;
      } catch {
        return false;
      } finally {
        clearTimeout(timer);
      }
    },
  });

export const useDocker = () => useQuery({ queryKey: ['docker'], queryFn: () => api<DockerView>('/api/fleet/docker'), staleTime: 15_000 });
// The console answers from a 15 s cache (core.NODES_TTL), so polling faster only re-reads it.
export const useNodes = () => useQuery({ queryKey: ['nodes'], queryFn: () => api<NodesDoc>('/api/nodes'), staleTime: 15_000 });
export const useProject = (name: string) =>
  useQuery({ queryKey: ['project', name], queryFn: () => api<ProjectDetail>(`/api/project/${encodeURIComponent(name)}`), staleTime: 30_000 });

/** A repo's README, read on the console's machine; the public build answers "absent". */
export const useProjectReadme = (name: string, enabled = true) =>
  useQuery({
    queryKey: ['project-readme', name],
    queryFn: () => api<ProjectReadme>(`/api/project/${encodeURIComponent(name)}/readme`),
    enabled: enabled && Boolean(name),
    staleTime: 5 * minute,
  });

export const useLake = () => useQuery({ queryKey: ['lake'], queryFn: () => api<Dict<any>>('/api/lake'), staleTime: 30_000 });
export const useLakeRuns = (limit = 100) =>
  useQuery({ queryKey: ['lake-runs', limit], queryFn: () => api<LakeRun[]>(`/api/lake/runs?limit=${limit}`), staleTime: 30_000 });
export const useLakeLines = () => useQuery({ queryKey: ['lake-lines'], queryFn: () => api<LakeLine[]>('/api/lake/lines'), staleTime: 30_000 });
export const useLakeReview = (days: number, repo?: string) =>
  useQuery({
    queryKey: ['lake-review', days, repo ?? ''],
    queryFn: () => api<Dict<any>>(`/api/lake/review?days=${days}${repo ? `&repo=${encodeURIComponent(repo)}` : ''}&limit=15`),
    placeholderData: keepPreviousData,
  });
/** agents-observe sessions, read again every 15 s for a day or less and every minute for a longer window. */
export const useObserveSessions = (window: string, enabled = true) =>
  useQuery({
    queryKey: ['observe-sessions', window],
    queryFn: () =>
      api<ObserveSessions>(
        `/api/agents/observe/sessions?window=${encodeURIComponent(window)}&limit=100&timeline=true`
      ),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: window === '1h' || window === '24h' ? 15_000 : 60_000,
  });
export const useObserveSession = (id: string, enabled = true) =>
  useQuery({
    queryKey: ['observe-session', id],
    queryFn: () =>
      api<ObserveDetail>(
        `/api/agents/observe/session?session=${encodeURIComponent(id)}&include=summary,subagents,usage,tools,failures`
      ),
    enabled: enabled && Boolean(id),
    refetchInterval: 15_000,
  });
/** What a session belongs to. Read apart from the session: it also asks Phoenix, which may be slow or down. */
export const useObserveLinks = (id: string, enabled = true) =>
  useQuery({
    queryKey: ['observe-links', id],
    queryFn: () =>
      api<ObserveDetail>(
        `/api/agents/observe/session?session=${encodeURIComponent(id)}&include=links`
      ),
    enabled: enabled && Boolean(id),
    refetchInterval: 60_000,
  });
/** Rollups read every session's events, so they come every 30 s for a day or less and every 2 min for longer. */
const rollupEvery = (window: string) => (window === '1h' || window === '24h' ? 30_000 : 120_000);
export const useObserveSummary = (window: string, by: string, enabled = true) =>
  useQuery({
    queryKey: ['observe-summary', window, by],
    queryFn: () =>
      api<ObserveSummary>(
        `/api/agents/observe/summary?window=${encodeURIComponent(window)}&group_by=${encodeURIComponent(by)}&timeline=true`
      ),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: rollupEvery(window),
  });
export const useObserveFlow = (window: string, enabled = true) =>
  useQuery({
    queryKey: ['observe-flow', window],
    queryFn: () =>
      api<ObserveFlow>(`/api/agents/observe/flow?window=${encodeURIComponent(window)}`),
    enabled,
    placeholderData: keepPreviousData,
    refetchInterval: rollupEvery(window),
  });
export const useObservability = () =>
  useQuery({ queryKey: ['observability'], queryFn: () => api<Dict<any>>('/api/observability'), staleTime: 20_000 });
export const useIndexCoverage = () =>
  useQuery({ queryKey: ['index-coverage'], queryFn: () => api<Dict<any>>('/api/index/coverage'), staleTime: 60_000 });

export const useContent = () => useQuery({ queryKey: ['content'], queryFn: () => api<Dict<any>>('/api/content'), staleTime: 30_000 });
export const useContentDocs = (site: string, view: string, q: string) =>
  useQuery({
    queryKey: ['content-docs', site, view, q],
    queryFn: () =>
      api<Dict<any>[]>(`/api/content/${encodeURIComponent(site)}/docs?view=${encodeURIComponent(view)}&q=${encodeURIComponent(q)}&limit=300`),
    placeholderData: keepPreviousData,
    enabled: Boolean(site),
  });

export const useConfig = () => useQuery({ queryKey: ['config'], queryFn: () => api<ConfigDoc>('/api/config') });
export const useAuth = () => useQuery({ queryKey: ['auth'], queryFn: () => api<AuthDoc>('/api/auth') });
export const useTuiStatus = () => useQuery({ queryKey: ['tui-status'], queryFn: () => api<TuiStatus>('/api/tui/status'), refetchInterval: 10_000 });

// --- The Work board (dash-gen work_board.py) --------------------------------
/** The PR queue, as `auto` serves it (the index and the detail cache until their TTL); the page's
 * "Read GitHub now" puts one forced read into this same cache entry. */
export const usePrQueue = () =>
  useQuery({ queryKey: ['prs', 'auto'], queryFn: () => api<PrQueue>('/api/prs?refresh=auto'), staleTime: 60_000, placeholderData: keepPreviousData });
/** One pull request in full, read live when its drawer opens (never part of the public build). */
export const usePrDetail = (key: string | null) =>
  useQuery({ queryKey: ['prs', 'detail', key], queryFn: () => api<PrDetail>(`/api/prs/detail?pr=${encodeURIComponent(key ?? '')}`),
    enabled: Boolean(key), staleTime: 30_000, retry: false });
/** The plans waiting for a confirm, what was applied and by whom, and the audit record's tail. */
export const usePrPlans = (enabled = true) =>
  useQuery({ queryKey: ['prs', 'plans'], queryFn: () => api<PrPlans>('/api/prs/plans?state=all'), enabled, staleTime: 15_000,
    placeholderData: keepPreviousData });
/** Every pending release, change by change, with the reviewer's verdict (never part of the public build). */
export const useReleaseNotes = (enabled = true) =>
  useQuery({ queryKey: ['releases', 'auto'], queryFn: () => api<ReleaseNotes>('/api/releases?refresh=auto'), enabled, staleTime: 60_000,
    placeholderData: keepPreviousData });
export const useWork = () => useQuery({ queryKey: ['work'], queryFn: () => api<WorkBoard>('/api/work'), staleTime: 30_000 });
/** The board as a staged plan would leave it; nothing is written. */
export const useWorkPreview = (plan: WorkPlan | null) =>
  useQuery({
    queryKey: ['work', 'preview', plan],
    queryFn: () => api<WorkBoard>('/api/work/preview', { method: 'POST', body: JSON.stringify({ plan }) }),
    enabled: plan != null,
    placeholderData: keepPreviousData,
    retry: false,
  });
export const useWorkItem = (key: string | null, enabled = true) =>
  useQuery({
    queryKey: ['work', 'item', key],
    queryFn: () => api<WorkItemDetail>(`/api/work/item?key=${encodeURIComponent(key ?? '')}`),
    enabled: enabled && Boolean(key),
    retry: false,
  });
export const usePullSpecs = (nwo: string | null, n: number | null) =>
  useQuery({
    queryKey: ['github', 'pull-specs', nwo, n],
    queryFn: () => api<PullSpecs>(`/api/github/repos/${nwo}/pulls/${n}/specs`),
    enabled: Boolean(nwo && n),
    staleTime: 60_000,
    retry: false,
  });

// --- The live expedite-sprint records (tools/sprint_record.py) ---------------
/** Read-only: a record changes only by a pull request, so there is no mutation here. */
export const useSprints = () => useQuery({ queryKey: ['sprints'], queryFn: () => api<SprintsDoc>('/api/sprints'), staleTime: minute });

// --- The workflow atlas (dash-gen workflow_atlas.py) ------------------------
export const useWorkflows = () => useQuery({ queryKey: ['workflows'], queryFn: () => api<WorkflowAtlas>('/api/workflows'), staleTime: minute });
/** Run health from the local lake; the published page carries its absent shape. */
export const useWorkflowHealth = (days = 30) =>
  useQuery({ queryKey: ['workflows', 'health', days], queryFn: () => api<WorkflowHealth>(`/api/workflows/health?days=${days}`), staleTime: minute, placeholderData: keepPreviousData });
export interface ScaffoldParams { kind: string; id: string; name?: string; cron?: string; purpose?: string }
/** A new workflow's preview — nothing is written (the workflow-new operation writes). */
export const useScaffold = (p: ScaffoldParams | null) =>
  useQuery({
    queryKey: ['workflows', 'scaffold', p],
    queryFn: () => api<Scaffold>('/api/workflows/scaffold', { method: 'POST', body: JSON.stringify(p) }),
    enabled: p != null && Boolean(p.id),
    placeholderData: keepPreviousData,
    retry: false,
  });
export const useDraftLint = (text: string | null, id = 'draft') =>
  useQuery({
    queryKey: ['workflows', 'lint', text, id],
    queryFn: () => api<DraftLint>('/api/workflows/lint', { method: 'POST', body: JSON.stringify({ text, id }) }),
    enabled: Boolean(text && text.trim()),
    placeholderData: keepPreviousData,
    retry: false,
  });

// --- GitHub ---------------------------------------------------------------
export const useGithubStatus = () =>
  useQuery({ queryKey: ['github', 'status'], queryFn: () => api<GithubStatus>('/api/github/status'), staleTime: 30_000 });
export const useGithubRepos = (enabled: boolean) =>
  useQuery({ queryKey: ['github', 'repos'], queryFn: () => api<GhRepo[]>('/api/github/repos'), enabled, staleTime: 60_000 });
export const useGithubRepo = (nwo: string, enabled = true) =>
  useQuery({ queryKey: ['github', 'repo', nwo], queryFn: () => api<GhRepoDetail>(`/api/github/repos/${nwo}`), enabled: enabled && /^[^/]+\/[^/]+$/.test(nwo), staleTime: 20_000 });
export const useGithubIssue = (nwo: string, n: number | null) =>
  useQuery({ queryKey: ['github', 'issue', nwo, n], queryFn: () => api<{ issue: GhIssue; comments: { id: number; user: string; body: string; created_at: string; html_url: string }[] }>(`/api/github/repos/${nwo}/issues/${n}`), enabled: n != null });
export const useGithubLog = () =>
  useQuery({ queryKey: ['github', 'log'], queryFn: () => api<GhAction[]>('/api/github/log'), refetchInterval: 15_000 });

// --- GitHub Projects (v2), read-only (gh_projects.py) ----------------------
// A console-only read with the operator's token: the public snapshot carries
// none of it (a private project's title must not reach Pages), so on the
// published page these answer 501 and the page says so.
export const useGhProjects = (enabled = true) =>
  useQuery({ queryKey: ['gh-projects'], queryFn: () => api<GhProjectsDoc>('/api/gh-projects'), enabled, staleTime: 5 * minute, retry: false });
/** Every item a board needs in one read (the API's cap); the table pages it in the browser. */
export const useGhProjectItems = (projectId: string | null) =>
  useQuery({
    queryKey: ['gh-projects', 'items', projectId],
    queryFn: () => api<GhProjectItemsDoc>(`/api/gh-projects/${encodeURIComponent(projectId ?? '')}/items?limit=500`),
    enabled: Boolean(projectId),
    staleTime: 5 * minute,
    retry: false,
  });

// --- The site: profile, pages, posts, public registries (site_docs.py) -----
export const useSite = (enabled = true) => useQuery({ queryKey: ['site'], queryFn: () => api<SiteIndex>('/api/site'), staleTime: 10 * minute, enabled });
export const useSitePage = (slug: string) =>
  useQuery({ queryKey: ['site', 'page', slug], queryFn: () => api<SitePage>(`/api/site/page/${encodeURIComponent(slug)}`), staleTime: 10 * minute });
export const useSitePost = (slug: string) =>
  useQuery({ queryKey: ['site', 'post', slug], queryFn: () => api<SitePost>(`/api/site/post/${encodeURIComponent(slug)}`), staleTime: 10 * minute });
/** The hub's documentation (hub_docs.py): the index, and one document by its address (its path without .md). */
export const useDocs = () => useQuery({ queryKey: ['docs'], queryFn: () => api<DocsIndex>('/api/docs'), staleTime: 10 * minute });
export const useDoc = (address: string) =>
  useQuery({
    queryKey: ['docs', address],
    queryFn: () => api<HubDoc>(`/api/docs/${address.split('/').map(encodeURIComponent).join('/')}`),
    staleTime: 10 * minute,
    enabled: Boolean(address),
  });
/** One committed registry (site_docs.PUBLIC_DATA). */
export const useData = <T = any>(name: string) =>
  useQuery({ queryKey: ['data', name], queryFn: () => api<T>(`/api/data/${encodeURIComponent(name)}`), staleTime: 5 * minute });
export const useGithubFleet = () => useQuery({ queryKey: ['github', 'fleet'], queryFn: () => api<GithubFleet>('/api/github/fleet'), staleTime: Infinity });
/** The published snapshot's own record (public build only). */
export const useManifest = () => useQuery({ queryKey: ['manifest'], queryFn: manifest, enabled: STATIC, staleTime: 5 * minute });

// --- Harness refinement + the assistant (docs/HARNESS-REFINEMENT.md) --------
export const useRefine = () => useQuery({ queryKey: ['refine'], queryFn: () => api<RefineDoc>('/api/refine'), staleTime: minute });
export const useEvidence = (stamp: string | null) =>
  useQuery({
    queryKey: ['refine', 'evidence', stamp],
    queryFn: () => api<EvidenceDoc>(`/api/refine/evidence/${encodeURIComponent(stamp ?? '')}`),
    enabled: Boolean(stamp),
    retry: false,
  });
export const useEvidenceFile = (stamp: string | null, path: string | null) =>
  useQuery({
    queryKey: ['refine', 'evidence', stamp, path],
    queryFn: () => api<TextFile>(`/api/refine/evidence/${encodeURIComponent(stamp ?? '')}/file?path=${encodeURIComponent(path ?? '')}`),
    enabled: Boolean(stamp && path),
    retry: false,
  });
export const useReviewFile = (runId: string | null, path: string | null) =>
  useQuery({
    queryKey: ['refine', 'review', runId, path],
    queryFn: () => api<TextFile>(`/api/refine/review/${encodeURIComponent(runId ?? '')}/file?path=${encodeURIComponent(path ?? '')}`),
    enabled: Boolean(runId && path),
    retry: false,
  });
// --- The fleet voice model (tools/voices.py; constitution § 23 rule 7) -------
export const useVoices = () => useQuery({ queryKey: ['voices'], queryFn: () => api<VoicesDoc>('/api/voices'), staleTime: minute });
// --- The loop switches (tools/console/switches.py; constitution § 17) ---------
/** Every loop's switch against its live variable. The console caches the GitHub reads 30 s; a `reread`
 *  above 0 asks it to read GitHub again. Read with the operator's token, so never on the public page. */
export const useSwitches = (reread = 0, enabled = true) =>
  useQuery({
    queryKey: ['switches', reread],
    enabled,
    queryFn: () => api<SwitchesDoc>(`/api/switches${reread ? '?refresh=true' : ''}`),
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  });
export const useAssist = () => useQuery({ queryKey: ['assist'], queryFn: () => api<AssistDoc>('/api/assist'), staleTime: minute });
/** The LangChain page: the local agent's switch, settings, model pin, kit and recent runs (ADR 0024). */
export const useLangChain = () => useQuery({ queryKey: ['langchain'], queryFn: () => api<LangChainDoc>('/api/langchain'), staleTime: minute });
/** How the assistant is observed: its messages, the page audit, the fleet pages shared now, its inventory
 *  entry. `live` re-reads it while the Assist page is open (the console caches both files by version). */
export const useAssistActivity = (days: number, live = false) =>
  useQuery({
    queryKey: ['assist-activity', days],
    queryFn: () => api<AssistActivity>(`/api/assist/activity?days=${days}&limit=40`),
    staleTime: 10_000,
    refetchInterval: live ? 15_000 : false,
  });
/** One job's tail from offset 0: the Assist page reads a finished answer through it. */
export const useJobTail = (id: string | null, live = false) =>
  useQuery({
    queryKey: ['job-tail', id],
    queryFn: () => api<JobTail>(`/api/jobs/${encodeURIComponent(id ?? '')}?offset=0`),
    enabled: Boolean(id),
    refetchInterval: live ? 2000 : false,
    retry: false,
  });

// --- The loop index, outcome learning and the fleet graph (orchestrationTypes.ts) ---
/** Every loop, one record each (docs/ORCHESTRATION.md). In the public snapshot too. */
export const useOrchestration = (enabled = true) =>
  useQuery({ queryKey: ['orchestration'], enabled, queryFn: () => api<OrchestrationIndex>('/api/orchestration'), staleTime: minute });
/** One loop with every setting it has (the id may be a Loops-page id). In the public snapshot too. */
export const useOrchestrationLoop = (id: string) =>
  useQuery({
    queryKey: ['orchestration', id],
    queryFn: () => api<OrchestrationLoopDoc>(`/api/orchestration/${encodeURIComponent(id)}`),
    enabled: Boolean(id),
    staleTime: minute,
  });

export interface LearnQuery {
  loop?: string;
  slots?: number;
  limit?: number;
}
/** Outcome learning, shadow only (docs/LEARNING.md), from a console's local lake: never on the public page. */
export const useLearn = (q: LearnQuery = {}, enabled = true) =>
  useQuery({
    queryKey: ['learn', q.loop ?? '', q.slots ?? 5, q.limit ?? 12],
    enabled,
    queryFn: () => {
      const qs = new URLSearchParams();
      if (q.loop) qs.set('loop', q.loop);
      if (q.slots) qs.set('slots', String(q.slots));
      if (q.limit) qs.set('limit', String(q.limit));
      const s = qs.toString();
      return api<LearnDoc>(`/api/learn${s ? `?${s}` : ''}`);
    },
    placeholderData: keepPreviousData,
    staleTime: minute,
  });

export interface GraphQuery {
  node?: string;
  /** `path`: the other end. */
  to?: string;
  text?: string;
  kind?: string;
  depth?: number;
  limit?: number;
  /** `diff`: the branch, tag or commit to compare with (the server's default when empty). */
  base?: string;
}
export type GraphAnswer = {
  summary: GraphSummary;
  find: GraphFind;
  show: GraphShow;
  impact: GraphWalk;
  lineage: GraphWalk;
  path: GraphPath;
  check: GraphCheck;
  report: GraphReport;
  diff: GraphDiff;
  export: GraphExport;
  modules: GraphModules;
};
/** The query for one question of the graph: what useGraph runs, and what a page asking several at once (useQueries) passes. */
export const graphQuery = <A extends keyof GraphAnswer>(action: A, q: GraphQuery = {}) => ({
  queryKey: [
    'graph',
    action,
    q.node ?? '',
    q.to ?? '',
    q.text ?? '',
    q.kind ?? '',
    q.depth ?? 0,
    q.limit ?? 0,
    q.base ?? '',
  ],
  queryFn: () => {
    const qs = new URLSearchParams({ action });
    if (q.node) qs.set('node', q.node);
    if (q.to) qs.set('to', q.to);
    if (q.text) qs.set('text', q.text);
    if (q.kind) qs.set('kind', q.kind);
    if (q.depth) qs.set('depth', String(q.depth));
    if (q.limit) qs.set('limit', String(q.limit));
    if (q.base) qs.set('base', q.base);
    return api<GraphAnswer[A]>(`/api/graph?${qs}`);
  },
  staleTime: 5 * minute,
});
/** One question of the fleet graph (docs/FLEET-GRAPH.md), read from a console's checkout: never on the public page. */
export const useGraph = <A extends keyof GraphAnswer>(
  action: A,
  q: GraphQuery = {},
  enabled = true
) => useQuery({ ...graphQuery(action, q), enabled });

/** What every repository commits, and one of them file by file (docs/SPACE-MAP.md), read from a console's checkouts. */
export const useSpaceFleet = () =>
  useQuery({ queryKey: ['space'], queryFn: () => api<SpaceFleetDoc>('/api/space') });
export const useSpaceRepo = (repo: string) =>
  useQuery({
    queryKey: ['space', repo],
    queryFn: () => api<SpaceRepoDoc>(`/api/space/${encodeURIComponent(repo)}`),
  });
