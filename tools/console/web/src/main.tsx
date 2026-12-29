import '@mantine/core/styles.css';
import '@mantine/notifications/styles.css';
import '@mantine/spotlight/styles.css';
import './styles.css';

import { StrictMode, Suspense, lazy } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router';
import { MantineProvider, localStorageColorSchemeManager } from '@mantine/core';
import { ModalsProvider } from '@mantine/modals';
import { Notifications } from '@mantine/notifications';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import { BASENAME, FRONT_DOOR, hasConsole } from './api/backend';
import { ApiError } from './api/errors';
import { LEGACY_ROUTES } from './lib/legacy';
import { PROFILE_PAGES } from './nav';
import { resolver, theme } from './theme';
import { Shell } from './components/Shell';
import { GlobalKeys } from './components/GlobalKeys';
import { CommandCenter } from './components/CommandCenter';
import { ErrorBoundary } from './components/ErrorBoundary';
import { TokenGate } from './components/TokenGate';
import { JobRunner } from './jobs/JobRunner';

import { Home } from './pages/Home';
import { Blog, Post } from './pages/Profile';
import { ProfilePage } from './pages/ProfilePage';
import { Portfolio } from './pages/Portfolio';
import { Engagements, Features, Roadmap, Toolbox } from './pages/Registries';
import { DocPage, DocsIndexPage } from './pages/Docs';
import { Work } from './pages/Work';
import { Sprints } from './pages/Sprints';
import { DeepDive } from './pages/DeepDive';
import { Connect } from './pages/Connect';
import { Overview } from './pages/Overview';
import { Projects } from './pages/Projects';
import { ProjectPage } from './pages/ProjectPage';
import { AppWorkspace, Apps } from './pages/Apps';
import { Desktop } from './pages/Desktop';
import { Inbox } from './pages/Inbox';
// The PR queue runs on a console only (the public build shows a notice), so its views load with the route.
const PrQueue = lazy(() => import('./pages/PrQueue').then((m) => ({ default: m.PrQueue })));
const Releases = lazy(() => import('./pages/Releases').then((m) => ({ default: m.Releases })));  // console-only, like the PR queue
const Stars = lazy(() => import('./pages/Stars').then((m) => ({ default: m.Stars })));  // its star map is heavy and it is rarely the first page
// The demo's recording is a large document and few pages need it.
const Demo = lazy(() => import('./pages/Demo').then((m) => ({ default: m.Demo })));
// The space map runs on a console only, and its drawing library is a chunk of its own inside it.
const Space = lazy(() => import('./pages/Space').then((m) => ({ default: m.Space })));
const SpaceRepo = lazy(() => import('./pages/SpaceRepo').then((m) => ({ default: m.SpaceRepo })));
import { Containers } from './pages/Containers';
import { Nodes } from './pages/Nodes';
import { ModelPlane } from './pages/ModelPlane';
import { Inventory } from './pages/Inventory';
import { HealthPage } from './pages/HealthPage';
import { Schedules } from './pages/Schedules';
import { Refine } from './pages/Refine';
import { Assist } from './pages/Assist';
import { LangChain } from './pages/LangChain';
import { Loops, LoopPage } from './pages/Loops';
// The loop index, outcome learning and the fleet graph load with their routes (the main chunk stays under its limit).
const Agents = lazy(() => import('./pages/Agents').then((m) => ({ default: m.Agents })));
const AgentPage = lazy(() => import('./pages/AgentPage').then((m) => ({ default: m.AgentPage })));
const Learning = lazy(() => import('./pages/Learning').then((m) => ({ default: m.Learning })));
const Graph = lazy(() => import('./pages/Graph').then((m) => ({ default: m.Graph })));
import { Workflows } from './pages/Workflows';
import { ActionPage, WorkflowPage } from './pages/WorkflowPage';
import { Costs } from './pages/Costs';
import { XeMeter } from './pages/XeMeter';
import { Activity } from './pages/Activity';
import { AgentSessions } from './pages/AgentSessions';
import { AgentSession } from './pages/AgentSession';
import { AgentFleet } from './pages/AgentFleet';
import { Live } from './pages/Live';
import { Traces } from './pages/Traces';
import { Lines } from './pages/Lines';
import { LogsPlane, MetricsPlane } from './pages/Planes';
import { CodeIndex } from './pages/CodeIndex';
import { ContentSites } from './pages/ContentSites';
import { ContentSite } from './pages/ContentSite';
import { Jobs, JobPage } from './pages/Jobs';
import { Operations, OperationPage } from './pages/Operations';
// xterm.js is the heaviest dependency and only the Terminal page needs it.
const TerminalPage = lazy(() => import('./pages/TerminalPage').then((m) => ({ default: m.TerminalPage })));
import { ConfigPage } from './pages/ConfigPage';
import { Voices } from './pages/Voices';
import { Switches } from './pages/Switches';
import { AuthPage } from './pages/AuthPage';
import { GithubPage, GithubRepoPage } from './pages/GithubPage';
import { GhProjects } from './pages/GhProjects';
import { NotFound } from './pages/NotFound';

const queryClient = new QueryClient({
  // A 4xx is the answer, not a hiccup: asking again only delays saying so.
  defaultOptions: { queries: { retry: (failures, error) => failures < 1 && !(error instanceof ApiError && error.status >= 400 && error.status < 500), refetchOnWindowFocus: true } },
});

const colorSchemeManager = localStorageColorSchemeManager({ key: 'console_theme' });

// The OS shell is its own chrome: the desktop, not a page inside the console's frame.
const desktop = <ErrorBoundary resetKey="desktop"><Desktop /></ErrorBoundary>;
// A site build may make the desktop the front door; the profile Home is then at /home.
const desktopFirst = FRONT_DOOR === 'desktop';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <MantineProvider theme={theme} cssVariablesResolver={resolver} defaultColorScheme="auto" colorSchemeManager={colorSchemeManager}>
        <ModalsProvider>
          <Notifications position="bottom-right" limit={4} />
          <BrowserRouter basename={BASENAME}>
            <JobRunner>
              <TokenGate />
              <GlobalKeys />
              <CommandCenter />
              <Routes>
                <Route path="desktop" element={desktop} />
                {desktopFirst ? <Route index element={desktop} /> : null}
                <Route element={<Shell />}>
                  {desktopFirst ? <Route path="home" element={<Home />} /> : <Route index element={<Home />} />}
                  {PROFILE_PAGES.map((slug) => <Route key={slug} path={slug} element={<ProfilePage key={slug} slug={slug} />} />)}
                  <Route path="portfolio" element={<Portfolio />} />
                  <Route
                    path="demo"
                    element={
                      <Suspense fallback={null}>
                        <Demo />
                      </Suspense>
                    }
                  />
                  <Route
                    path="demo/:stop"
                    element={
                      <Suspense fallback={null}>
                        <Demo />
                      </Suspense>
                    }
                  />
                  <Route path="blog" element={<Blog />} />
                  <Route path="blog/:slug" element={<Post />} />
                  <Route path="overview" element={<Overview />} />
                  <Route path="roadmap" element={<Roadmap />} />
                  <Route path="features" element={<Features />} />
                  <Route path="engagements" element={<Engagements />} />
                  <Route path="toolbox" element={<Toolbox />} />
                  <Route path="documentation" element={<DocsIndexPage />} />
                  <Route path="documentation/*" element={<DocPage />} />
                  <Route path="connect" element={<Connect />} />
                  <Route path="projects" element={<Projects />} />
                  <Route path="projects/:name" element={<ProjectPage />} />
                  <Route path="apps" element={<Apps />} />
                  <Route path="apps/:id" element={<AppWorkspace />} />
                  <Route path="inbox" element={<Inbox />} />
                  <Route path="prs" element={<Suspense fallback={null}><PrQueue /></Suspense>} />
                  <Route path="releases" element={<Suspense fallback={null}><Releases /></Suspense>} />
                  <Route path="stars" element={<Suspense fallback={null}><Stars /></Suspense>} />
                  <Route path="containers" element={<Containers />} />
                  <Route path="nodes" element={<Nodes />} />
                  <Route path="models" element={<ModelPlane />} />
                  <Route
                    path="space"
                    element={
                      <Suspense fallback={null}>
                        <Space />
                      </Suspense>
                    }
                  />
                  <Route
                    path="space/:repo"
                    element={
                      <Suspense fallback={null}>
                        <SpaceRepo />
                      </Suspense>
                    }
                  />
                  <Route path="github" element={<GithubPage />} />
                  <Route path="github/:owner/:repo" element={<GithubRepoPage />} />
                  <Route path="gh-projects" element={<GhProjects />} />
                  <Route path="agents" element={<Suspense fallback={null}><Agents /></Suspense>} />
                  <Route path="agents/:id" element={<Suspense fallback={null}><AgentPage /></Suspense>} />
                  <Route path="harnesses" element={<Inventory />} />
                  <Route path="harnesses/health" element={<HealthPage />} />
                  <Route path="schedules" element={<Schedules />} />
                  <Route path="loops" element={<Loops />} />
                  <Route path="loops/:id" element={<LoopPage />} />
                  <Route path="switches" element={<Switches />} />
                  <Route path="workflows" element={<Workflows />} />
                  <Route path="workflows/actions/*" element={<ActionPage />} />
                  <Route path="workflows/:id" element={<WorkflowPage />} />
                  <Route path="work" element={<Work />} />
                  <Route path="sprints" element={<Sprints />} />
                  <Route path="refine" element={<Refine />} />
                  <Route path="learning" element={<Suspense fallback={null}><Learning /></Suspense>} />
                  <Route path="graph" element={<Suspense fallback={null}><Graph /></Suspense>} />
                  <Route path="assist" element={<Assist />} />
                  <Route path="langchain" element={<LangChain />} />
                  <Route path="deep-dive" element={<DeepDive />} />
                  <Route path="costs" element={<Costs />} />
                  <Route path="xe" element={<XeMeter />} />
                  <Route path="activity" element={<Activity />} />
                  <Route path="activity/fleet" element={<AgentFleet />} />
                  <Route path="activity/live" element={<AgentSessions />} />
                  <Route path="activity/live/:session" element={<AgentSession />} />
                  <Route path="live" element={<Live />} />
                  <Route path="observe/traces" element={<Traces />} />
                  <Route path="observe/lines" element={<Lines />} />
                  <Route path="observe/logs" element={<LogsPlane />} />
                  <Route path="observe/metrics" element={<MetricsPlane />} />
                  <Route path="observe/index" element={<CodeIndex />} />
                  <Route path="content" element={<ContentSites />} />
                  <Route path="content/:site" element={<ContentSite />} />
                  <Route path="voices" element={<Voices />} />
                  <Route path="jobs" element={<Jobs />} />
                  <Route path="jobs/:id" element={<JobPage />} />
                  <Route path="ops" element={<Operations />} />
                  <Route path="ops/:id" element={<OperationPage />} />
                  <Route path="terminal" element={<Suspense fallback={null}><TerminalPage /></Suspense>} />
                  <Route path="config" element={<ConfigPage />} />
                  <Route path="config/:section" element={<ConfigPage />} />
                  {/* Credentials are a console's; the public page connects instead. */}
                  <Route path="auth" element={hasConsole() ? <AuthPage /> : <Navigate to="/connect" replace />} />
                  {Object.entries(LEGACY_ROUTES).map(([from, dest]) => <Route key={from} path={from} element={<Navigate to={dest} replace />} />)}
                  <Route path="*" element={<NotFound />} />
                </Route>
              </Routes>
            </JobRunner>
          </BrowserRouter>
        </ModalsProvider>
      </MantineProvider>
    </QueryClientProvider>
  </StrictMode>,
);
