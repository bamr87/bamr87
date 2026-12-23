// Experience, explored: engagements by kind of work, and the roles as a
// timeline, a table or the systems they used, all narrowed by the same two
// filters. The filters and the presentation live in the address.
import { useState } from 'react';
import { useSearchParams } from 'react-router';
import {
  Badge,
  Button,
  Chip,
  Collapse,
  Group,
  List,
  SegmentedControl,
  Select,
  Text,
  Timeline,
} from '@mantine/core';
import { IconBriefcase, IconChevronDown, IconChevronUp } from '@tabler/icons-react';
import type { Career, CareerRole } from '../api/careerTypes';
import { HBars } from '../components/Charts';
import { DataTable } from '../components/DataTable';
import { SimpleGrid } from '../components/Layout';
import { Empty, External, Section, StatTile } from '../components/ui';
import u from '../styles/utils.module.css';
import { byTheme, engagements, filterRoles, span, systemsOf } from './careerView';

export function ExperienceExplore({ career }: { career: Career }) {
  const [params, setParams] = useSearchParams();
  const themeAsked = params.get('theme');
  const theme = themeAsked && career.themes[themeAsked] ? themeAsked : null;
  const system = params.get('system');
  const as = params.get('as') ?? 'timeline';
  const set = (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  const roles = filterRoles(career.roles, theme, system);
  const systems = systemsOf(career.roles);
  const kinds = byTheme(career);
  const total = kinds.reduce((n, k) => n + k.count, 0);
  const narrowed = Boolean(theme || system);
  // The open roles: the newest at first, and every match once a filter is on.
  const [open, setOpen] = useState<string[]>([career.roles[0]?.id ?? '']);
  const isOpen = (r: CareerRole) => narrowed || open.includes(r.id);
  const allOpen = career.roles.every((r) => open.includes(r.id));

  return (
    <>
      <SimpleGrid cols={{ base: 2, md: 4 }}>
        <StatTile
          label="Experience"
          value="15+ years"
          sub={`in finance and IT, since ${career.roles.at(-1)?.start.slice(0, 4)}`}
        />
        <StatTile label="Engagements" value={total} sub="projects listed on my CV" />
        <StatTile
          label="Companies"
          value={new Set(career.roles.map((r) => r.company)).size}
          sub="as employee or consultant"
        />
        <StatTile label="Systems" value={systems.length} sub="named in these roles" />
      </SimpleGrid>

      <Section
        title="What the work was"
        description="Engagements by kind. Pick one to see the roles behind it."
      >
        <HBars
          rows={kinds.map((k) => ({ ...k }))}
          label="label"
          value="count"
          onPick={(r) => set('theme', r.id === theme ? null : String(r.id))}
        />
      </Section>

      <Section
        title="Roles"
        description={`${roles.length} of ${career.roles.length} roles${theme ? `, showing ${career.themes[theme]} work` : ''}${system ? `, using ${system}` : ''}.`}
        actions={
          <SegmentedControl
            size="xs"
            aria-label="Show roles as"
            value={as}
            onChange={(v) => set('as', v === 'timeline' ? null : v)}
            data={[
              { label: 'Timeline', value: 'timeline' },
              { label: 'Table', value: 'table' },
              { label: 'Systems', value: 'systems' },
            ]}
          />
        }
      >
        <Group gap="xs" mb="md" wrap="wrap">
          <Chip.Group value={theme ?? ''} onChange={(v) => set('theme', String(v) || null)}>
            <Chip size="xs" value="">
              All work
            </Chip>
            {Object.entries(career.themes).map(([id, label]) => (
              <Chip key={id} size="xs" value={id}>
                {label}
              </Chip>
            ))}
          </Chip.Group>
          <Select
            size="xs"
            aria-label="System"
            placeholder="Any system"
            searchable
            clearable
            w={190}
            value={system}
            onChange={(v) => set('system', v)}
            data={systems.map((s) => s.system)}
          />
        </Group>
        {!roles.length ? <Empty>No role matches both filters. Clear one of them.</Empty> : null}
        {as === 'timeline' && roles.length ? (
          <>
            {narrowed ? null : (
              <Button
                size="compact-xs"
                variant="default"
                mb="md"
                onClick={() => setOpen(allOpen ? [] : career.roles.map((r) => r.id))}
              >
                {allOpen ? 'Fold every role' : 'Open every role'}
              </Button>
            )}
            <Timeline bulletSize={26} lineWidth={2} active={roles.filter((r) => !r.end).length - 1}>
              {roles.map((r) => (
                <Timeline.Item
                  key={r.id}
                  bullet={<IconBriefcase size={14} />}
                  title={`${r.company} — ${r.title}`}
                  data-role={r.id}
                >
                  <Text size="xs" c="dimmed">
                    {span(r)} · {r.industry} · {r.scope} · {r.location}
                  </Text>
                  <Text size="sm" mt={4} maw={760}>
                    {r.summary}
                    {r.link ? (
                      <>
                        {' '}
                        <External href={r.link} size="sm">
                          Visit
                        </External>
                      </>
                    ) : null}
                  </Text>
                  <Collapse expanded={isOpen(r)}>
                    <List size="sm" mt="xs" spacing={4} maw={760}>
                      {r.highlights.map((h) => (
                        <List.Item key={h.text}>
                          {h.text}{' '}
                          <Badge size="xs" variant="default">
                            {career.themes[h.theme] ?? h.theme}
                          </Badge>
                        </List.Item>
                      ))}
                    </List>
                    <Group gap={4} mt="xs">
                      {r.systems.map((s) => (
                        <Badge key={s} size="sm" variant="light" tt="none">
                          {s}
                        </Badge>
                      ))}
                    </Group>
                  </Collapse>
                  {narrowed ? null : (
                    <Button
                      size="compact-xs"
                      variant="subtle"
                      mt={6}
                      aria-expanded={isOpen(r)}
                      aria-label={`${isOpen(r) ? 'Hide' : 'Show'} details of ${r.title} at ${r.company}`}
                      rightSection={
                        isOpen(r) ? <IconChevronUp size={12} /> : <IconChevronDown size={12} />
                      }
                      onClick={() =>
                        setOpen(isOpen(r) ? open.filter((x) => x !== r.id) : [...open, r.id])
                      }
                    >
                      {isOpen(r) ? 'Less' : 'Details'}
                    </Button>
                  )}
                </Timeline.Item>
              ))}
            </Timeline>
          </>
        ) : null}
        {as === 'table' && roles.length ? (
          <DataTable
            rows={roles}
            rowKey={(r) => r.id}
            rowLabel={(r) => `${r.title} at ${r.company}`}
            minWidth={760}
            columns={[
              {
                key: 'when',
                header: 'when',
                sort: (r) => r.start,
                render: (r) => <span className={u.nowrap}>{span(r)}</span>,
              },
              {
                key: 'company',
                header: 'company',
                sort: (r) => r.company,
                render: (r) => (
                  <Text size="sm" fw={600}>
                    {r.company}
                  </Text>
                ),
              },
              { key: 'title', header: 'role', sort: (r) => r.title, render: (r) => r.title },
              {
                key: 'industry',
                header: 'industry',
                sort: (r) => r.industry,
                render: (r) => r.industry,
              },
              { key: 'scope', header: 'scope', sort: (r) => r.scope, render: (r) => r.scope },
              {
                key: 'n',
                header: 'engagements',
                num: true,
                sort: engagements,
                render: (r) => engagements(r) || '—',
              },
            ]}
          />
        ) : null}
        {as === 'systems' && roles.length ? (
          <DataTable
            rows={systemsOf(roles)}
            rowKey={(s) => s.system}
            minWidth={480}
            dense
            initialSort={{ key: 'n', desc: true }}
            columns={[
              {
                key: 'system',
                header: 'system',
                sort: (s) => s.system,
                render: (s) => (
                  <Text size="sm" fw={600}>
                    {s.system}
                  </Text>
                ),
              },
              {
                key: 'n',
                header: 'companies',
                num: true,
                sort: (s) => s.companies.length,
                render: (s) => s.companies.length,
              },
              { key: 'where', header: 'used at', render: (s) => s.companies.join(', ') },
            ]}
          />
        ) : null}
      </Section>

      <Section title="Education">
        <SimpleGrid cols={{ base: 1, sm: 3 }}>
          {career.education.map((e) => (
            <StatTile
              key={e.degree}
              label={`${e.school}, ${e.year}`}
              value={<Text fw={600}>{e.degree}</Text>}
              sub={e.note}
            />
          ))}
        </SimpleGrid>
      </Section>
    </>
  );
}
