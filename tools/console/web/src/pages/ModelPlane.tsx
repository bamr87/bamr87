// The Hugging Face model plane (ADR 0033 H5; GET /api/model-plane, docs/HUGGINGFACE.md): every
// open-weight model the fleet pins, what the node holds and serves, which model each repo loads for
// each role, and the account's collections. The console runs the plane's own command in the
// projects/model-plane submodule (tools/fleetcore/modelplane.py), so this page reads what
// `tools/dash hf` prints. Read-only: pulling, loading and evaluating stay the plane's deploy steps.
import {
  Accordion,
  Anchor,
  Badge,
  Button,
  Group,
  Paper,
  Select,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Tooltip,
  UnstyledButton,
} from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router';
import { api } from '../api/client';
import { hasConsole } from '../api/backend';
import { HBars } from '../components/Charts';
import { SimpleGrid } from '../components/Layout';
import {
  Banner,
  Empty,
  External,
  Load,
  LocalOnly,
  Meter,
  Mono,
  PageHeader,
  Section,
  StatTile,
  Status,
} from '../components/ui';
import { to } from '../lib/links';
import {
  diskTone,
  filterModels,
  findingTone,
  gb,
  headline,
  hubUrl,
  isTab,
  options,
  runtimeTone,
  score,
  servers,
  setExtra,
  setRows,
  space,
  STATE_HINT,
  stateRows,
  stateTone,
  type PlaneDoc,
  type PlaneModel,
  type PlaneRepo,
  type SetRow,
  type Tab,
} from './modelPlaneView';

const SOURCE = 'https://github.com/bamr87/model-plane';
/** A short cell (a pill, a figure, a runtime's name) keeps to one line; the long ones wrap. */
const NW = { whiteSpace: 'nowrap' } as const;
/** A pill in a table cell at its own width: a Badge hides its overflow, so an auto-width column would
 *  otherwise shrink it to "a…" beside a long column of prose. */
const Pill = ({ children }: { children: ReactNode }) => (
  <span style={{ display: 'inline-block', minWidth: 'max-content' }}>{children}</span>
);

export function ModelPlane() {
  return (
    <>
      <PageHeader
        title="Models"
        description="The Hugging Face model plane on the x870e node (ADR 0033): every open-weight model the fleet pins by commit and digest, what the node holds and serves, which model each repo loads for each role, and the account's collections. Read from the projects/model-plane submodule; nothing here pulls, loads or evaluates."
      />
      {hasConsole() ? (
        <Body />
      ) : (
        <LocalOnly what="The model plane runs projects/model-plane on the operator's machine" />
      )}
    </>
  );
}

function Body() {
  const [sp, setSp] = useSearchParams();
  const q = useQuery({
    queryKey: ['model-plane'],
    queryFn: () => api<PlaneDoc>('/api/model-plane'),
  });
  const raw = sp.get('tab');
  const tab: Tab = isTab(raw) ? raw : 'overview';
  const set = (next: Record<string, string | undefined>) => {
    const qs = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(next)) v ? qs.set(k, v) : qs.delete(k);
    if (qs.get('tab') === 'overview') qs.delete('tab');
    setSp(qs, { replace: true });
  };
  return (
    <Load q={q}>
      {(doc) => {
        if (!doc.available) {
          return (
            <Banner tone="warn" title="The model plane cannot be read here">
              {doc.reason ?? 'No reason was given.'} The plane is its own repository,{' '}
              <External href={SOURCE}>bamr87/model-plane</External>, checked out as{' '}
              <Mono>projects/model-plane</Mono>.
            </Banner>
          );
        }
        const p = doc.plane ?? {};
        const h = headline(doc);
        return (
          <>
            <Group gap="xs" mb="sm" wrap="wrap">
              <Text size="xs" c="dimmed">
                <External
                  href={doc.source?.commit ? `${SOURCE}/tree/${doc.source.commit}` : SOURCE}
                  size="xs"
                >
                  bamr87/model-plane{doc.source?.commit ? ` @ ${doc.source.commit}` : ''}
                </External>{' '}
                · node {p.node ?? '—'} · read {doc.read_at ?? '—'}
                {doc.source?.probed === false ? ' · servers not asked' : ''}
              </Text>
              <Button
                size="compact-xs"
                variant="default"
                loading={q.isFetching}
                onClick={() => q.refetch()}
              >
                Read again
              </Button>
            </Group>
            {p.store && p.store.exists === false ? (
              <Banner tone="info" title="This console cannot see the model store">
                <Mono>{p.store.hf_home ?? 'the store'}</Mono> is not visible from here, so every
                model reads absent. A console in a container does not mount it: run one on the node
                itself (<Mono>tools/dash console</Mono>) to see what the node holds.
              </Banner>
            ) : null}
            <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="md">
              <StatTile
                label="In the store"
                value={`${h.present} of ${h.models}`}
                meter={<Meter value={h.present} cap={Math.max(1, h.models)} tone="info" />}
                sub={`${gb(h.bytesOnDisk)} of ${gb(h.bytes)} GB · ${space(p.store?.free_bytes)} free`}
              />
              <StatTile
                label="Servers answering"
                value={`${h.answering} of ${h.servers}`}
                tone={h.silent.length ? 'crit' : undefined}
                sub={
                  h.silent.length
                    ? `silent: ${h.silent.join(', ')}`
                    : doc.source?.probed === false
                      ? 'not asked this time'
                      : 'every installed server answered'
                }
              />
              <StatTile
                label="Repos aligned"
                value={`${h.aligned} of ${h.repos}`}
                sub={`${(p.repos ?? []).filter((r) => r.state === 'conflict').length} conflict · ${(p.repos ?? []).filter((r) => r.state === 'change').length} change · ${(p.repos ?? []).filter((r) => r.state === 'env').length} env`}
              />
              <StatTile
                label="Needs attention"
                value={h.attention}
                tone={(p.summary?.errors ?? 0) > 0 ? 'crit' : undefined}
                sub={`${(doc.unloadable ?? []).length} advertised and not in the store · ${(p.findings ?? []).length} finding(s)`}
              />
            </SimpleGrid>
            <Tabs
              value={tab}
              onChange={(v) => set({ tab: v ?? undefined })}
              keepMounted={false}
              mt="lg"
            >
              <Tabs.List mb="md">
                <Tabs.Tab value="overview">Overview</Tabs.Tab>
                <Tabs.Tab value="models">
                  Models{' '}
                  <Badge size="xs" variant="light" ml={4}>
                    {h.models}
                  </Badge>
                </Tabs.Tab>
                <Tabs.Tab value="repos">
                  Repos{' '}
                  <Badge size="xs" variant="light" ml={4}>
                    {h.repos}
                  </Badge>
                </Tabs.Tab>
                <Tabs.Tab value="runtimes">Runtimes</Tabs.Tab>
                <Tabs.Tab value="account">
                  Account{' '}
                  <Badge size="xs" variant="light" ml={4}>
                    {(doc.account?.collections ?? []).length}
                  </Badge>
                </Tabs.Tab>
              </Tabs.List>
              <Tabs.Panel value="overview">
                <Overview doc={doc} onState={(state) => set({ tab: 'repos', state })} />
              </Tabs.Panel>
              <Tabs.Panel value="models">
                <Models models={p.models ?? []} filter={sp} set={set} />
              </Tabs.Panel>
              <Tabs.Panel value="repos">
                <Repos
                  repos={p.repos ?? []}
                  state={sp.get('state') ?? ''}
                  repo={sp.get('repo') ?? ''}
                  set={set}
                />
              </Tabs.Panel>
              <Tabs.Panel value="runtimes">
                <Runtimes doc={doc} />
              </Tabs.Panel>
              <Tabs.Panel value="account">
                <Account doc={doc} />
              </Tabs.Panel>
            </Tabs>
          </>
        );
      }}
    </Load>
  );
}

function Overview({ doc, onState }: { doc: PlaneDoc; onState: (state: string) => void }) {
  const p = doc.plane ?? {};
  const unloadable = doc.unloadable ?? [];
  const findings = p.findings ?? [];
  return (
    <>
      <Section
        title="Needs attention"
        mt={0}
        description="What a client of the plane would trip on, and the plane's own notes. Each one names its model."
      >
        {unloadable.length === 0 && findings.length === 0 ? (
          <Empty>
            Nothing: every advertised model is in the store, and the plane has no notes.
          </Empty>
        ) : null}
        {unloadable.length ? (
          <Banner
            tone="warn"
            title={`${unloadable.length} model(s) advertised and not in the store`}
          >
            {[...new Set(unloadable.map((u) => u.runtime))].join(', ')} lists{' '}
            {unloadable.map((u) => u.model).join(', ')} in its own model list, but the files are not
            in the store, so a client that picks one from that list fails to load it. Pull them (
            <Mono>tools/dash hf pull --model &lt;id&gt; --apply</Mono>), or install a preset that
            names only what is in the store.
          </Banner>
        ) : null}
        {findings.length ? (
          <Stack gap={6} mt="sm">
            {findings.map((f, i) => (
              <Group key={i} gap="sm" wrap="nowrap" align="flex-start">
                <span style={{ flexShrink: 0 }}>
                  <Status tone={findingTone(f.level)}>{f.rule ?? f.level ?? 'note'}</Status>
                </span>
                <Text size="sm">{f.message}</Text>
              </Group>
            ))}
          </Stack>
        ) : null}
      </Section>
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="xl">
        <Section
          title="Size by set"
          description="What pulling each set fetches, in GB, and how much of it the store already holds. A model in two sets counts in both."
        >
          <HBars
            rows={setRows(p.models)}
            label="set"
            value="gb"
            extra={(r) => setExtra(r as SetRow)}
          />
        </Section>
        <Section
          title="Repos by state"
          description="How far each repo's profile is from using the plane. Pick a state to list its repos."
        >
          <HBars
            rows={stateRows(p.repos)}
            label="state"
            value="count"
            onPick={(r) => onState(String(r.state))}
          />
          <Stack gap={2} mt="sm">
            {stateRows(p.repos).map((r) => (
              <Text key={r.state} size="xs" c="dimmed">
                <Text span fw={600} c="var(--mantine-color-text)">
                  {r.state}
                </Text>{' '}
                {STATE_HINT[r.state] ?? ''}
              </Text>
            ))}
          </Stack>
        </Section>
      </SimpleGrid>
    </>
  );
}

const pick = (v: string | null) => (v ? v : undefined);

function Models({
  models,
  filter,
  set,
}: {
  models: PlaneModel[];
  filter: URLSearchParams;
  set: (n: Record<string, string | undefined>) => void;
}) {
  const f = {
    capability: filter.get('capability') ?? '',
    runtime: filter.get('runtime') ?? '',
    set: filter.get('set') ?? '',
    disk: filter.get('disk') ?? '',
    q: filter.get('q') ?? '',
  };
  const rows = filterModels(models, f);
  return (
    <>
      <Group gap="sm" mb="md" wrap="wrap" align="flex-end">
        <TextInput
          label="Search"
          placeholder="model, repository or repo"
          size="xs"
          value={f.q}
          onChange={(e) => set({ q: e.currentTarget.value || undefined })}
          w={220}
        />
        <Select
          label="Capability"
          size="xs"
          clearable
          data={options(models, (m) => m.capability)}
          value={f.capability || null}
          onChange={(v) => set({ capability: pick(v) })}
          w={150}
        />
        <Select
          label="Runtime"
          size="xs"
          clearable
          data={options(models, (m) => m.runtime)}
          value={f.runtime || null}
          onChange={(v) => set({ runtime: pick(v) })}
          w={150}
        />
        <Select
          label="Set"
          size="xs"
          clearable
          data={options(models, (m) => m.sets)}
          value={f.set || null}
          onChange={(v) => set({ set: pick(v) })}
          w={130}
        />
        <Select
          label="On disk"
          size="xs"
          clearable
          data={options(models, (m) => m.disk)}
          value={f.disk || null}
          onChange={(v) => set({ disk: pick(v) })}
          w={120}
        />
        <Text size="xs" c="dimmed">
          {rows.length} of {models.length}
        </Text>
      </Group>
      {rows.length === 0 ? (
        <Empty>No model matches these filters.</Empty>
      ) : (
        <Paper p="md">
          <Table.ScrollContainer minWidth={960}>
            <Table verticalSpacing={4} striped>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Model</Table.Th>
                  <Table.Th>Capability</Table.Th>
                  <Table.Th>Runtime</Table.Th>
                  <Table.Th>Sets</Table.Th>
                  <Table.Th ta="right">GB</Table.Th>
                  <Table.Th>Fit</Table.Th>
                  <Table.Th>On disk</Table.Th>
                  <Table.Th>Served</Table.Th>
                  <Table.Th ta="right" title="the repos whose profiles name this model">
                    Repos
                  </Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {rows.map((m) => (
                  <Table.Tr key={m.id}>
                    <Table.Td>
                      <Text size="sm" fw={500}>
                        {m.id}
                      </Text>
                      {m.repo ? (
                        <External href={hubUrl(m)} size="xs">
                          {m.repo}
                          {m.revision ? ` @ ${m.revision.slice(0, 12)}` : ''}
                        </External>
                      ) : null}
                    </Table.Td>
                    <Table.Td>{m.capability ?? '—'}</Table.Td>
                    <Table.Td style={NW}>{m.runtime ?? '—'}</Table.Td>
                    <Table.Td>
                      <Group gap={4}>
                        {(m.sets ?? []).map((s) => (
                          <Badge key={s} size="xs" variant="light" color="gray" tt="none">
                            {s}
                          </Badge>
                        ))}
                      </Group>
                    </Table.Td>
                    <Table.Td ta="right" data-num style={NW}>
                      {gb(m.bytes)}
                    </Table.Td>
                    <Table.Td style={NW}>{m.fit ?? '—'}</Table.Td>
                    <Table.Td style={NW}>
                      <Pill>
                        <Status tone={diskTone(m.disk)}>{m.disk ?? 'unknown'}</Status>
                      </Pill>
                    </Table.Td>
                    <Table.Td style={NW}>
                      {m.served == null ? (
                        <Text span size="sm" c="dimmed">
                          not a server
                        </Text>
                      ) : m.served ? (
                        m.loaded ? (
                          'loaded'
                        ) : (
                          'yes'
                        )
                      ) : (
                        'no'
                      )}
                    </Table.Td>
                    <Table.Td style={NW} ta="right" data-num>
                      {(m.consumers ?? []).length ? (
                        <Tooltip label={(m.consumers ?? []).join(', ')} multiline maw={320}>
                          <Text
                            span
                            size="sm"
                            aria-label={`used by ${(m.consumers ?? []).join(', ')}`}
                          >
                            {(m.consumers ?? []).length}
                          </Text>
                        </Tooltip>
                      ) : (
                        <Text span size="sm" c="dimmed">
                          0
                        </Text>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Paper>
      )}
    </>
  );
}

function Repos({
  repos,
  state,
  repo,
  set,
}: {
  repos: PlaneRepo[];
  state: string;
  repo: string;
  set: (n: Record<string, string | undefined>) => void;
}) {
  const rows = repos.filter((r) => !state || r.state === state);
  return (
    <>
      <Group gap="sm" mb="md" wrap="wrap" align="flex-end">
        <Select
          label="State"
          size="xs"
          clearable
          data={stateRows(repos).map((r) => r.state)}
          value={state || null}
          onChange={(v) => set({ state: pick(v) })}
          w={160}
        />
        <Text size="xs" c="dimmed">
          {rows.length} of {repos.length} · pick a repo for its roles, models and scores
        </Text>
      </Group>
      {repo ? <Profile repo={repo} onClose={() => set({ repo: undefined })} /> : null}
      <Paper p="md">
        <Table.ScrollContainer minWidth={860}>
          <Table verticalSpacing={4} striped highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Repo</Table.Th>
                <Table.Th>State</Table.Th>
                <Table.Th>Specializations</Table.Th>
                <Table.Th ta="right">Roles bound</Table.Th>
                <Table.Th>Next step</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((r) => (
                <Table.Tr key={r.repo} aria-selected={r.repo === repo}>
                  <Table.Td>
                    <UnstyledButton
                      onClick={() => set({ repo: r.repo })}
                      aria-label={`${r.repo}: its model profile`}
                    >
                      <Text size="sm" fw={500} c="var(--accent)" style={NW}>
                        {r.repo}
                      </Text>
                    </UnstyledButton>
                  </Table.Td>
                  <Table.Td style={NW}>
                    <Pill>
                      <Status tone={stateTone(r.state)} title={STATE_HINT[r.state ?? '']}>
                        {r.state ?? 'unknown'}
                      </Status>
                    </Pill>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm">{(r.specializations ?? []).join(', ') || '—'}</Text>
                  </Table.Td>
                  <Table.Td ta="right" data-num style={NW}>
                    {r.bound ?? 0} of {r.roles ?? 0}
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm" lineClamp={2} title={r.next}>
                      {r.next || '—'}
                    </Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Paper>
    </>
  );
}

type Row = Record<string, any>;

function Profile({ repo, onClose }: { repo: string; onClose: () => void }) {
  const q = useQuery({
    queryKey: ['model-plane-profile', repo],
    queryFn: () => api<Row>(`/api/model-plane/profile/${encodeURIComponent(repo)}`),
  });
  return (
    <Section
      mt={0}
      title={`${repo}'s model profile`}
      actions={
        <>
          <Anchor component={Link} to={to.project(repo)} size="xs">
            the project
          </Anchor>
          <Button size="compact-xs" variant="default" onClick={onClose}>
            Close
          </Button>
        </>
      }
    >
      <Load q={q}>
        {(d) => (
          <Stack gap="sm" mb="lg">
            <Group gap="xs">
              <Status tone={stateTone(d.state)} title={STATE_HINT[d.state ?? '']}>
                {d.state ?? 'unknown'}
              </Status>
              <Text size="sm">{(d.specializations ?? []).join(', ')}</Text>
            </Group>
            {d.today ? (
              <Text size="sm">
                <Text span c="dimmed">
                  Today:{' '}
                </Text>
                {d.today}
              </Text>
            ) : null}
            {d.next ? (
              <Text size="sm">
                <Text span c="dimmed">
                  Next:{' '}
                </Text>
                {d.next}
              </Text>
            ) : null}
            {(d.roles ?? []).map((role: Row) => {
              const benches: string[] = (role.benchmarks ?? []).map((b: Row) => b.id);
              return (
                <Paper p="md" key={role.role}>
                  <Group gap="sm" mb={6} wrap="wrap">
                    <Text fw={600} size="sm">
                      {role.role}
                    </Text>
                    <Badge size="xs" variant="light" color="gray" tt="none">
                      {role.capability}
                    </Badge>
                    {role.gate ? (
                      <Text size="xs" c="dimmed">
                        gated by {role.gate}
                      </Text>
                    ) : null}
                  </Group>
                  {role.blocked ? (
                    <Group gap="xs" wrap="nowrap" align="flex-start" mb={6}>
                      <span style={{ flexShrink: 0 }}>
                        <Status tone="warn">blocked</Status>
                      </span>
                      <Text size="xs">{String(role.blocked)}</Text>
                    </Group>
                  ) : null}
                  <Table.ScrollContainer minWidth={640}>
                    <Table verticalSpacing={2}>
                      <Table.Thead>
                        <Table.Tr>
                          <Table.Th>Model</Table.Th>
                          <Table.Th>Through</Table.Th>
                          <Table.Th>On disk</Table.Th>
                          <Table.Th>Served</Table.Th>
                          {benches.map((b) => (
                            <Table.Th key={b} ta="right">
                              {b}
                            </Table.Th>
                          ))}
                        </Table.Tr>
                      </Table.Thead>
                      <Table.Tbody>
                        {(role.models ?? []).map((m: Row) => (
                          <Table.Tr key={m.name}>
                            <Table.Td>
                              <Text size="sm" fw={m.bound ? 600 : 400}>
                                {m.name}
                                {m.bound ? ' · loads now' : ''}
                              </Text>
                            </Table.Td>
                            <Table.Td style={NW}>{m.via ?? '—'}</Table.Td>
                            <Table.Td style={NW}>
                              {m.disk == null ? (
                                <Text span size="sm" c="dimmed">
                                  {m.kind === 'ollama' ? 'in Ollama' : '—'}
                                </Text>
                              ) : (
                                <Pill>
                                  <Status tone={diskTone(m.disk)}>{m.disk}</Status>
                                </Pill>
                              )}
                            </Table.Td>
                            <Table.Td>
                              {m.served
                                ? m.served_as && m.served_as !== m.name
                                  ? `as ${m.served_as}`
                                  : 'yes'
                                : 'no'}
                            </Table.Td>
                            {benches.map((b) => (
                              <Table.Td key={b} ta="right" data-num>
                                {score(m.scores?.[b])}
                              </Table.Td>
                            ))}
                          </Table.Tr>
                        ))}
                      </Table.Tbody>
                    </Table>
                  </Table.ScrollContainer>
                </Paper>
              );
            })}
            <Text size="xs" c="dimmed">
              A score is the latest recorded run (
              <Mono>tools/dash hf eval {repo} --role &lt;role&gt; --run --record</Mono>); — is not
              measured yet. A switch is the repo's own pull request, held to its gate.
            </Text>
          </Stack>
        )}
      </Load>
    </Section>
  );
}

function Runtimes({ doc }: { doc: PlaneDoc }) {
  const p = doc.plane ?? {};
  const unloadable = new Set((doc.unloadable ?? []).map((u) => `${u.runtime}/${u.model}`));
  const gpu = p.gpu ?? {};
  return (
    <>
      <Paper p="md">
        <Table.ScrollContainer minWidth={760}>
          <Table verticalSpacing={4} striped>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Runtime</Table.Th>
                <Table.Th>Kind</Table.Th>
                <Table.Th>State</Table.Th>
                <Table.Th>Serves</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {Object.entries(p.runtimes ?? {}).map(([name, rt]) => (
                <Table.Tr key={name}>
                  <Table.Td style={NW}>
                    <Text size="sm" fw={500}>
                      {name}
                    </Text>
                  </Table.Td>
                  <Table.Td>{rt.kind ?? '—'}</Table.Td>
                  <Table.Td style={NW}>
                    <Pill>
                      <Status tone={runtimeTone(rt)}>
                        {rt.answering === true
                          ? 'answering'
                          : rt.answering === false
                            ? rt.status === 'active'
                              ? 'not answering'
                              : (rt.status ?? 'not answering')
                            : (rt.status ?? '—')}
                      </Status>
                    </Pill>
                  </Table.Td>
                  <Table.Td>
                    {(rt.served ?? []).length === 0 ? (
                      <Text span size="sm" c="dimmed">
                        {rt.kind === 'server'
                          ? 'nothing listed'
                          : 'loaded by the repo that uses it'}
                      </Text>
                    ) : (
                      <Group gap={4}>
                        {(rt.served ?? []).map((s) => (
                          <Badge
                            key={s}
                            size="sm"
                            variant={unloadable.has(`${name}/${s}`) ? 'outline' : 'light'}
                            color={unloadable.has(`${name}/${s}`) ? 'yellow' : 'gray'}
                            tt="none"
                            title={
                              unloadable.has(`${name}/${s}`)
                                ? 'advertised, not in the store'
                                : undefined
                            }
                          >
                            {s}
                            {unloadable.has(`${name}/${s}`) ? ' · not in store' : ''}
                          </Badge>
                        ))}
                      </Group>
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      </Paper>
      <Section
        title="The card"
        description="What the GPU holds for the plane. A model larger than the budget needs the card alone: the plane's notes name which."
      >
        <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
          <StatTile label="VRAM" value={gpu.vram_gb != null ? `${gpu.vram_gb} GB` : '—'} />
          <StatTile
            label="Budget for the plane"
            value={gpu.budget_gb != null ? `${gpu.budget_gb} GB` : '—'}
          />
          <StatTile
            label="Held by resident models"
            value={gpu.resident_gb != null ? `${gpu.resident_gb} GB` : '—'}
            meter={
              gpu.budget_gb ? <Meter value={gpu.resident_gb ?? 0} cap={gpu.budget_gb} /> : undefined
            }
          />
        </SimpleGrid>
      </Section>
      <Text size="xs" c="dimmed" mt="md">
        {servers(p).length} server(s) asked on loopback
        {doc.source?.probed === false ? ' (not this time)' : ''}. The store is{' '}
        <Mono>{p.store?.hf_home ?? '—'}</Mono>, with {space(p.store?.free_bytes)} free and a floor
        of {space(p.store?.floor_bytes)}.
      </Text>
    </>
  );
}

function Account({ doc }: { doc: PlaneDoc }) {
  const a = doc.account ?? {};
  const cols = a.collections ?? [];
  const linked = cols.filter((c) => c.url).length;
  return (
    <>
      <Text size="sm" mb="sm">
        The plane acts as the Hugging Face account{' '}
        {a.user ? (
          <External href={`https://huggingface.co/${a.user}`}>{a.user}</External>
        ) : (
          <Text span c="dimmed">
            (none recorded)
          </Text>
        )}
        : one collection per specialization, each model at its pinned repository with its roles and
        why it is there.{' '}
        {linked < cols.length
          ? `${cols.length - linked} of ${cols.length} have no slug recorded yet (the plane's account/collections.yml), so they are listed without a link.`
          : 'Each links to the account on the Hub, where a private one needs the account signed in.'}
      </Text>
      {a.reason ? (
        <Banner tone="warn" title="The collections could not be planned">
          {a.reason}
        </Banner>
      ) : null}
      {cols.length === 0 ? (
        <Empty>No collection is planned.</Empty>
      ) : (
        <Accordion variant="separated" multiple>
          {cols.map((c) => (
            <Accordion.Item key={c.specialization} value={c.specialization}>
              <Accordion.Control>
                <Group gap="sm" wrap="wrap">
                  <Text size="sm" fw={600}>
                    {c.title ?? c.specialization}
                  </Text>
                  <Badge size="xs" variant="light" color="gray" tt="none">
                    {c.specialization}
                  </Badge>
                  <Badge size="xs" variant="light" color={c.private ? 'gray' : 'teal'} tt="none">
                    {c.private ? 'private' : 'public'}
                  </Badge>
                  <Text size="xs" c="dimmed">
                    {c.count ?? (c.items ?? []).length} model(s)
                  </Text>
                </Group>
              </Accordion.Control>
              <Accordion.Panel>
                <Group gap="sm" mb="xs" wrap="wrap">
                  <Text size="sm" c="dimmed">
                    {c.description}
                  </Text>
                  {c.url ? (
                    <External href={c.url} size="sm">
                      open on the Hub
                    </External>
                  ) : null}
                </Group>
                <Table.ScrollContainer minWidth={640}>
                  <Table verticalSpacing={2}>
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>Repository</Table.Th>
                        <Table.Th>Roles</Table.Th>
                        <Table.Th>Why</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {(c.items ?? []).map((i) => (
                        <Table.Tr key={i.repo}>
                          <Table.Td>
                            <External href={`https://huggingface.co/${i.repo}`} size="sm">
                              {i.repo}
                            </External>
                          </Table.Td>
                          <Table.Td>
                            <Text size="sm">{(i.roles ?? []).join(', ')}</Text>
                          </Table.Td>
                          <Table.Td>
                            <Text size="xs" c="dimmed" lineClamp={2} title={i.note}>
                              {i.note}
                            </Text>
                          </Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
              </Accordion.Panel>
            </Accordion.Item>
          ))}
        </Accordion>
      )}
    </>
  );
}
