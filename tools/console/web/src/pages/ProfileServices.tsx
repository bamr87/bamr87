// Services, explored: a problem picker that ranks the services, the services
// side by side as cards or a table, how an engagement runs, case studies, FAQ.
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import {
  Accordion,
  Anchor,
  Badge,
  Button,
  Card,
  Chip,
  Group,
  List,
  SegmentedControl,
  Stack,
  Text,
  Timeline,
} from '@mantine/core';
import type { Career, CareerService } from '../api/careerTypes';
import { DataTable } from '../components/DataTable';
import { SimpleGrid } from '../components/Layout';
import { External, Section } from '../components/ui';
import { to } from '../lib/links';
import { matchServices } from './careerView';

const contactFor = (ids: string[]) =>
  `${to.page('contact')}?service=${ids.map(encodeURIComponent).join(',')}`;

export function ServicesExplore({ career }: { career: Career }) {
  const [params, setParams] = useSearchParams();
  const table = params.get('as') === 'table';
  const [picked, setPicked] = useState<string[]>([]);
  const matches = matchServices(career, picked);
  const top = matches.slice(0, 3);
  return (
    <>
      <Text maw={860}>
        {career.copy.services} <External href={career.contact.site}>Visit the practice</External>
      </Text>

      <Section title="What's slowing you down?" description="Pick everything that sounds familiar.">
        <Chip.Group multiple value={picked} onChange={setPicked}>
          <Group gap="xs">
            {career.problems.map((p) => (
              <Chip key={p.id} value={p.id} size="sm">
                {p.text}
              </Chip>
            ))}
          </Group>
        </Chip.Group>
        <div aria-live="polite" data-matches={matches.length}>
          {top.length ? (
            <>
              <SimpleGrid cols={{ base: 1, sm: 3 }} mt="md">
                {top.map(({ service, because }, i) => (
                  <Card key={service.id} withBorder padding="md" radius="md">
                    <Group justify="space-between" gap={6}>
                      <Text fw={600}>{service.title}</Text>
                      {i === 0 ? (
                        <Badge size="xs" variant="light">
                          Start here
                        </Badge>
                      ) : null}
                    </Group>
                    <Text size="sm" mt={4}>
                      {service.text}
                    </Text>
                    <Text size="xs" c="dimmed" mt="xs">
                      Because: {because.join('; ')}.
                    </Text>
                  </Card>
                ))}
              </SimpleGrid>
              <Button
                size="xs"
                mt="md"
                component={Link}
                to={contactFor(top.map((m) => m.service.id))}
              >
                Write to me about this
              </Button>
            </>
          ) : null}
        </div>
      </Section>

      <Section
        title="Services"
        actions={
          <SegmentedControl
            size="xs"
            aria-label="Show services as"
            value={table ? 'table' : 'cards'}
            onChange={(v) => setParams(v === 'table' ? { as: 'table' } : {}, { replace: true })}
            data={[
              { label: 'Details', value: 'cards' },
              { label: 'Compare', value: 'table' },
            ]}
          />
        }
      >
        {table ? (
          <DataTable
            rows={career.services}
            rowKey={(s) => s.id}
            rowLabel={(s) => s.title}
            minWidth={860}
            columns={[
              {
                key: 'title',
                header: 'service',
                sort: (s) => s.title,
                render: (s) => (
                  <Text size="sm" fw={600}>
                    {s.title}
                  </Text>
                ),
              },
              { key: 'fit', header: 'a fit when', render: (s) => <Text size="sm">{s.fit}</Text> },
              { key: 'time', header: 'how long', render: (s) => <Text size="sm">{s.time}</Text> },
              {
                key: 'platforms',
                header: 'platforms',
                render: (s) => <Text size="sm">{s.platforms.join(', ')}</Text>,
              },
            ]}
          />
        ) : (
          <Accordion variant="separated" defaultValue={career.services[0]?.id}>
            {career.services.map((s) => (
              <ServiceItem key={s.id} s={s} career={career} />
            ))}
          </Accordion>
        )}
      </Section>

      <Section title="How an engagement runs">
        <Timeline bulletSize={24} lineWidth={2} active={career.process.length}>
          {career.process.map((p, i) => (
            <Timeline.Item
              key={p.title}
              bullet={
                <Text span size="xs" fw={700}>
                  {i + 1}
                </Text>
              }
              title={p.title}
            >
              <Text size="sm" maw={760}>
                {p.text}
              </Text>
            </Timeline.Item>
          ))}
        </Timeline>
      </Section>

      <Section
        title="Case studies"
        description="Anonymized snapshots of real projects, from my enterprise career and my practice."
      >
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
          {career.cases.map((c) => (
            <Card key={c.slug} withBorder padding="md" radius="md">
              <Text component="div" fw={600}>
                <External href={`${career.contact.site}/case-studies/${c.slug}/`}>
                  {c.title}
                </External>
              </Text>
              <Text size="sm" mt={4}>
                {c.text}
              </Text>
            </Card>
          ))}
        </SimpleGrid>
      </Section>

      <Section title="Common questions">
        <Accordion variant="contained">
          {career.faq.map((f) => (
            <Accordion.Item key={f.q} value={f.q}>
              <Accordion.Control>{f.q}</Accordion.Control>
              <Accordion.Panel>
                <Text size="sm" maw={760}>
                  {f.a}
                </Text>
              </Accordion.Panel>
            </Accordion.Item>
          ))}
        </Accordion>
        <Button mt="lg" component={Link} to={to.page('contact')}>
          Get in touch
        </Button>
      </Section>
    </>
  );
}

function ServiceItem({ s, career }: { s: CareerService; career: Career }) {
  const cases = career.cases.filter((c) => c.services.includes(s.id));
  return (
    <Accordion.Item value={s.id}>
      <Accordion.Control>
        <Text fw={600}>{s.title}</Text>
        <Text size="sm" c="dimmed">
          {s.text}
        </Text>
      </Accordion.Control>
      <Accordion.Panel>
        <Stack gap="sm" maw={820}>
          <List size="sm" spacing={4}>
            {s.does.map((d) => (
              <List.Item key={d}>{d}</List.Item>
            ))}
          </List>
          <Text size="sm">
            <b>A fit when:</b> {s.fit}
          </Text>
          <Text size="sm">
            <b>How long:</b> {s.time}
          </Text>
          <Group gap={4}>
            {s.platforms.map((p) => (
              <Badge key={p} variant="light" tt="none" size="sm">
                {p}
              </Badge>
            ))}
          </Group>
          {cases.length ? (
            <Text size="sm" component="div">
              <b>Seen in:</b>{' '}
              {cases.map((c, i) => (
                <span key={c.slug}>
                  {i ? ', ' : ''}
                  <External href={`${career.contact.site}/case-studies/${c.slug}/`} size="sm">
                    {c.title}
                  </External>
                </span>
              ))}
            </Text>
          ) : null}
          <Group gap="md">
            <External href={`${career.contact.site}/services/${s.id}/`} size="sm">
              {s.title} in full
            </External>
            <Anchor component={Link} to={contactFor([s.id])} size="sm">
              Write to me about {s.title}
            </Anchor>
          </Group>
        </Stack>
      </Accordion.Panel>
    </Accordion.Item>
  );
}
