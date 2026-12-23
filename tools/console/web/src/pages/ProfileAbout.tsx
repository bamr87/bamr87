// About, explored: the career as four chapters, the principles with what each
// looks like in practice, and a skills explorer that shows where each was used.
import { useState } from 'react';
import { Link } from 'react-router';
import { Anchor, Button, Card, Group, Paper, Stack, Stepper, Text, TextInput } from '@mantine/core';
import { IconSearch } from '@tabler/icons-react';
import type { Career } from '../api/careerTypes';
import { SimpleGrid } from '../components/Layout';
import { Empty, External, Section } from '../components/ui';
import { to } from '../lib/links';
import { searchSkills, span, usedAt } from './careerView';

export function AboutExplore({ career }: { career: Career }) {
  const [step, setStep] = useState(career.path.length - 1);
  const chapter = career.path[step];
  return (
    <>
      <Text maw={860}>{career.copy.about}</Text>
      <Group gap="xs" mt="md">
        <Button size="xs" component={Link} to={to.page('contact')}>
          Get in touch
        </Button>
        <Button size="xs" variant="default" component={Link} to={to.page('services')}>
          How I can help
        </Button>
      </Group>

      <Section title="How I got here" description="Four chapters. Pick one.">
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
          <Stepper active={step} onStepClick={setStep} size="sm" orientation="vertical">
            {career.path.map((c) => (
              <Stepper.Step key={c.title} label={c.title} description={c.years} />
            ))}
          </Stepper>
          {chapter ? (
            <Paper withBorder p="md" radius="md" aria-live="polite" data-chapter={step + 1}>
              <Text fw={600}>
                {chapter.title}, {chapter.years}
              </Text>
              <Text size="sm" mt={4} maw={760}>
                {chapter.text}
              </Text>
              <Stack gap={2} mt="sm">
                {career.roles
                  .filter((r) => chapter.roles.includes(r.id))
                  .map((r) => (
                    <Text key={r.id} size="sm" c="dimmed">
                      {r.company}: {r.title} ({span(r)})
                    </Text>
                  ))}
              </Stack>
              <Anchor
                component={Link}
                to={to.page('experience')}
                size="sm"
                mt="xs"
                display="inline-block"
              >
                See every role
              </Anchor>
            </Paper>
          ) : null}
        </SimpleGrid>
      </Section>

      <Section
        title="People over profits"
        description="What I believe, and what it looks like in the work."
      >
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }}>
          {career.principles.map((p) => (
            <Card key={p.title} withBorder padding="md" radius="md">
              <Text fw={600}>{p.title}</Text>
              <Text size="sm" mt={4}>
                {p.text}
              </Text>
              <Text size="sm" c="dimmed" mt="xs">
                {p.practice}
              </Text>
            </Card>
          ))}
        </SimpleGrid>
      </Section>

      <Skills career={career} />

      <Section
        title="What I'm building"
        description="Open source, in public."
        actions={
          <Anchor component={Link} to={to.portfolio()} size="sm">
            Full portfolio
          </Anchor>
        }
      >
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }}>
          {career.projects.map((p) => (
            <Card key={p.name} withBorder padding="md" radius="md">
              <Text component="div" fw={600}>
                <External href={p.url}>{p.name}</External>
              </Text>
              <Text size="sm" mt={4}>
                {p.text}
              </Text>
            </Card>
          ))}
        </SimpleGrid>
      </Section>

      <Section title="Outside the office">
        <Text size="sm" maw={860}>
          {career.copy.outside}
        </Text>
      </Section>
    </>
  );
}

function Skills({ career }: { career: Career }) {
  const [q, setQ] = useState('');
  const [picked, setPicked] = useState<string | null>(null);
  const groups = searchSkills(career.skills, q);
  const where = picked ? usedAt(career, picked) : null;
  return (
    <Section
      title="Skills"
      description="Pick a skill to see where I used it."
      actions={
        <TextInput
          size="xs"
          aria-label="Search skills"
          placeholder="Search skills"
          leftSection={<IconSearch size={14} />}
          value={q}
          onChange={(e) => setQ(e.currentTarget.value)}
        />
      }
    >
      <Paper
        withBorder
        p="sm"
        radius="md"
        mb="md"
        aria-live="polite"
        data-skill={picked ?? undefined}
      >
        {!picked || !where ? (
          <Text size="sm" c="dimmed">
            Nothing picked yet. Try QAD EE, Python or Claude Code.
          </Text>
        ) : (
          <>
            <Text size="sm" fw={600}>
              {picked}
            </Text>
            {where.roles.length ? (
              <Text size="sm">At work: {where.roles.map((r) => r.company).join(', ')}</Text>
            ) : null}
            {where.projects.length ? (
              <Text size="sm" component="div">
                In the open:{' '}
                {where.projects.map((p, i) => (
                  <span key={p.name}>
                    {i ? ', ' : ''}
                    <External href={p.url} size="sm">
                      {p.name}
                    </External>
                  </span>
                ))}
              </Text>
            ) : null}
            {!where.roles.length && !where.projects.length ? (
              <Text size="sm" c="dimmed">
                On my CV, but not tied to a role or project listed here.
              </Text>
            ) : null}
          </>
        )}
      </Paper>
      {groups.length ? (
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          {groups.map((g) => (
            <div key={g.category}>
              <Text size="xs" fw={700} c="dimmed" mb={6}>
                {g.category}
              </Text>
              <Group gap={6}>
                {g.items.map((s) => (
                  <Button
                    key={s}
                    size="compact-xs"
                    variant={picked === s ? 'filled' : 'default'}
                    aria-pressed={picked === s}
                    onClick={() => setPicked(picked === s ? null : s)}
                  >
                    {s}
                  </Button>
                ))}
              </Group>
            </div>
          ))}
        </SimpleGrid>
      ) : (
        <Empty>No skill matches “{q}”.</Empty>
      )}
    </Section>
  );
}
