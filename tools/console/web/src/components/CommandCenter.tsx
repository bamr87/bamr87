// One palette for going anywhere and running anything: ':' (keys v1) or ⌘K.
// Pages, every registry project, fleet apps, loops, workflows, config blocks, content sites and the
// allowlisted operations. Picking an operation that takes parameters opens its
// page with the form; one that takes none runs (through the same confirm gate).
// Opened empty, it leads with the pages this browser visited last.
import { useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { Spotlight, type SpotlightActionGroupData } from '@mantine/spotlight';
import { Badge } from '@mantine/core';
import {
  IconAffiliate,
  IconAppWindow,
  IconApps,
  IconClock,
  IconFileText,
  IconGitBranch,
  IconPlayerPlay,
  IconRepeat,
  IconSearch,
  IconSettings,
} from '@tabler/icons-react';
import { useQueryClient } from '@tanstack/react-query';
import { OPEN_EVENT } from '../api/backend';
import { useOps, useStateDoc } from '../api/hooks';
import type { AppsDoc, Dict, WorkflowAtlas } from '../api/types';
import { useRunner } from '../jobs/JobRunner';
import { FLAT } from '../nav';
import { onDesktop as isDesktop, to } from '../lib/links';
import { recentPages, type RecentPage } from '../lib/prefs';

export function CommandCenter() {
  const routerNavigate = useNavigate();
  const onDesktop = isDesktop(useLocation().pathname);
  const state = useStateDoc();
  const ops = useOps();
  const qc = useQueryClient();
  const { runOp } = useRunner();
  const [query, setQuery] = useState('');
  const [recent, setRecent] = useState<RecentPage[]>([]);

  const actions = useMemo<SpotlightActionGroupData[]>(() => {
    // On the Desktop a pick opens a window there instead of leaving it.
    const navigate = (path: string) => {
      if (onDesktop) window.dispatchEvent(new CustomEvent(OPEN_EVENT, { detail: { path } }));
      else routerNavigate(path);
    };
    const go = (path: string) => () => navigate(path);
    const pages = FLAT.map((it) => ({
      id: `page:${it.to}`, label: it.label, description: it.hint, leftSection: <it.icon size={18} stroke={1.6} />, onClick: go(it.to),
    }));
    const projects = (state.data?.registry.projects ?? []).map((p) => ({
      id: `project:${p.name}`, label: p.name, description: [p.category, p.status].filter(Boolean).join(' · '),
      keywords: ['project', 'repo', p.category ?? ''], leftSection: <IconAppWindow size={18} stroke={1.6} />, onClick: go(to.project(p.name)),
    }));
    // The launcher comes from the cache once the Apps page has been opened.
    const apps = (qc.getQueryData<AppsDoc>(['apps'])?.apps ?? []).filter((a) => a.embed === 'frame').map((a) => ({
      id: `app:${a.id}`, label: `Open ${a.name}`, description: `${a.type} · ${a.framework ?? ''} · ${a.targets.map((t) => t.id).join(', ')}`,
      keywords: ['app', 'open', 'frontend', a.type, a.framework ?? ''], leftSection: <IconApps size={18} stroke={1.6} />, onClick: go(to.app(a.id)),
    }));
    const loops = (state.data?.loops ?? []).map((l) => ({
      id: `loop:${l.id}`, label: l.title, description: `${l.workflow}.yml · ${l.cron_human}`, keywords: ['loop', l.workflow],
      leftSection: <IconRepeat size={18} stroke={1.6} />, onClick: go(to.loop(l.id)),
    }));
    // Content sites come from the cache when the Content page has been opened;
    // the palette never fetches the atlas just to list names.
    const content = qc.getQueryData<Dict<any>>(['content']);
    const sites = ((content?.sites ?? content?.declared ?? []) as Dict<any>[]).map((s) => {
      const name = String(s.site ?? s.name);
      return { id: `site:${name}`, label: name, description: 'content site', keywords: ['content', 'site'], leftSection: <IconFileText size={18} stroke={1.6} />, onClick: go(to.site(name)) };
    });
    // Workflows likewise come from the cache (the Workflows page, an op form).
    const atlas = qc.getQueryData<WorkflowAtlas>(['workflows']);
    const workflows = (atlas?.workflows ?? []).map((w) => ({
      id: `workflow:${w.id}`, label: `${w.id}.yml`, description: `${w.name} · ${w.purpose_text ?? ''}`.slice(0, 140), keywords: ['workflow', w.group, ...w.triggers],
      leftSection: <IconGitBranch size={18} stroke={1.6} />, onClick: go(to.workflow(w.id)),
    }));
    // The fleet graph's tools, each opening the page where it runs (docs/FLEET-GRAPH.md).
    const graph = (
      [
        ['report', 'what depends on a node or a hub file, as Markdown for a PR'],
        ['diff', 'what this checkout adds to or drops from a branch'],
        ['check', 'the findings, each with its fix'],
        ['modules', 'every console module scored, the lowest first'],
        ['export', 'the whole graph as JSON'],
      ] as const
    ).map(([act, says]) => ({
      id: `graph:${act}`,
      label: `Graph: ${act}`,
      description: says,
      keywords: ['graph', act, 'impact', 'lineage'],
      leftSection: <IconAffiliate size={18} stroke={1.6} />,
      onClick: go(to.graphTool(act)),
    }));
    const config = [
      'toolchain',
      'schedule',
      'remediation',
      'issue_pipeline',
      'evolution',
      'harness',
      'graph',
      'harnesses',
      'rotation',
      'variables',
    ].map((k) => ({
      id: `config:${k}`,
      label: `${k}:`,
      description: 'fleet.yml block',
      keywords: ['config', 'fleet.yml'],
      leftSection: <IconSettings size={18} stroke={1.6} />,
      onClick: go(to.config(k)),
    }));
    const operations = (ops.data ?? []).map((o) => ({
      id: `op:${o.id}`, label: o.title, description: `${o.id} · ${o.desc}`, keywords: [o.id, o.group, 'run'],
      leftSection: <IconPlayerPlay size={18} stroke={1.6} />,
      rightSection: o.remote_write ? <Badge size="xs" color="yellow" variant="light">can write</Badge> : undefined,
      onClick: () => (o.params.length ? navigate(to.op(o.id)) : void runOp(o.id, {})),
    }));
    // Only with nothing typed: a query finds these pages under their own groups.
    const recents = query.trim() ? [] : recent.map((r) => ({
      id: `recent:${r.path}`, label: r.label, description: r.path, leftSection: <IconClock size={18} stroke={1.6} />, onClick: go(r.path),
    }));
    return [
      { group: 'Recent', actions: recents },
      { group: 'Go to', actions: pages },
      { group: 'Run an operation', actions: operations },
      { group: 'Projects', actions: projects },
      { group: 'Apps', actions: apps },
      { group: 'Loops', actions: loops },
      { group: 'Workflows', actions: workflows },
      { group: 'Graph', actions: graph },
      { group: 'Content sites', actions: sites },
      { group: 'Config', actions: config },
    ];
  }, [state.data, ops.data, routerNavigate, onDesktop, runOp, qc, query, recent]);

  return (
    <Spotlight
      actions={actions}
      query={query}
      onQueryChange={setQuery}
      onSpotlightOpen={() => setRecent(recentPages())}
      nothingFound="Nothing matches"
      highlightQuery
      limit={40}
      scrollable
      maxHeight={520}
      shortcut={null}
      searchProps={{ leftSection: <IconSearch size={18} />, placeholder: 'Go to a page or project, or run an operation…' }}
    />
  );
}
