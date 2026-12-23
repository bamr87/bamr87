// Contact, explored: a message composer and every other way to reach me. The
// page sends nothing and keeps nothing: the message opens in the visitor's own
// email program, or is copied. ?service= (from Services) fills the first field.
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import {
  Anchor,
  Button,
  Card,
  CopyButton,
  Group,
  MultiSelect,
  Paper,
  Select,
  Stack,
  Text,
  Textarea,
  TextInput,
} from '@mantine/core';
import { IconCheck, IconCopy, IconMail } from '@tabler/icons-react';
import type { Career } from '../api/careerTypes';
import { useSite } from '../api/hooks';
import { SimpleGrid } from '../components/Layout';
import { External, Section } from '../components/ui';
import { to } from '../lib/links';
import { composeMessage, mailto, type Draft } from './careerView';
import css from './ProfilePage.module.css';

export function ContactExplore({ career }: { career: Career }) {
  const site = useSite();
  const [params] = useSearchParams();
  const [d, setD] = useState<Draft>(() => {
    const asked = (params.get('service') ?? '').split(',');
    return {
      name: '',
      services: career.services.filter((s) => asked.includes(s.id)).map((s) => s.title),
      systems: '',
      problem: '',
      timeline: null,
    };
  });
  const set = (patch: Partial<Draft>) => setD((cur) => ({ ...cur, ...patch }));
  const message = composeMessage(career.contact.greeting, d);
  const address = career.contact.work;
  return (
    <>
      <Text maw={860}>{career.copy.contact}</Text>

      <Section
        title="Write to me about consulting"
        description="Every field is optional. This page sends and stores nothing: the message opens in your own email program."
      >
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
          <Stack gap="sm">
            <MultiSelect
              label="What it's about"
              placeholder={d.services.length ? undefined : 'Pick one or more'}
              data={career.services.map((s) => s.title)}
              value={d.services}
              onChange={(services) => set({ services })}
              clearable
            />
            <Textarea
              label="What matters most right now"
              placeholder="The one or two problems you'd fix first"
              autosize
              minRows={3}
              maxRows={8}
              maxLength={1000}
              value={d.problem}
              onChange={(e) => set({ problem: e.currentTarget.value })}
            />
            <TextInput
              label="Systems you use"
              placeholder="QuickBooks, Excel, an old ERP"
              maxLength={200}
              value={d.systems}
              onChange={(e) => set({ systems: e.currentTarget.value })}
            />
            <Select
              label="Timeline"
              placeholder="No rush"
              data={career.contact.timelines}
              value={d.timeline}
              onChange={(timeline) => set({ timeline })}
              clearable
            />
            <TextInput
              label="Your name"
              autoComplete="name"
              maxLength={100}
              value={d.name}
              onChange={(e) => set({ name: e.currentTarget.value })}
            />
          </Stack>
          <Paper withBorder p="md" radius="md">
            <Text size="xs" c="dimmed">
              To: {address}
            </Text>
            <Text size="xs" c="dimmed" mb="sm">
              Subject: {message.subject}
            </Text>
            <div className={css.message} data-message>
              {message.body}
            </div>
            <Group gap="xs" mt="md">
              <Button
                size="xs"
                component="a"
                href={mailto(address, message)}
                leftSection={<IconMail size={14} />}
              >
                Open in email
              </Button>
              <CopyButton value={`To: ${address}\nSubject: ${message.subject}\n\n${message.body}`}>
                {({ copied, copy }) => (
                  <Button
                    size="xs"
                    variant="default"
                    onClick={copy}
                    leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
                  >
                    {copied ? 'Copied' : 'Copy message'}
                  </Button>
                )}
              </CopyButton>
            </Group>
          </Paper>
        </SimpleGrid>
      </Section>

      <Section title="Other ways to reach me">
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
          {(site.data?.profile.links ?? []).map((l) => {
            const mail = l.url.startsWith('mailto:') ? l.url.slice(7) : null;
            return (
              <Card key={l.url} withBorder padding="md" radius="md">
                <Text size="sm" fw={600}>
                  {mail ? 'Personal email' : l.label}
                </Text>
                {mail ? (
                  <Group gap="xs" justify="space-between">
                    <Anchor href={l.url} size="sm">
                      {mail}
                    </Anchor>
                    <CopyButton value={mail}>
                      {({ copied, copy }) => (
                        <Button size="compact-xs" variant="default" onClick={copy}>
                          {copied ? 'Copied address' : 'Copy address'}
                        </Button>
                      )}
                    </CopyButton>
                  </Group>
                ) : (
                  <External href={l.url} size="sm">
                    {l.url.replace(/^https:\/\/(www\.)?/, '')}
                  </External>
                )}
              </Card>
            );
          })}
        </SimpleGrid>
      </Section>

      <Section title="Working on something open source?">
        <Text size="sm" maw={860}>
          Every project in the{' '}
          <Anchor component={Link} to={to.portfolio()} size="sm">
            portfolio
          </Anchor>{' '}
          takes issues and pull requests in its own repository. Say what you expected, what happened
          and how to reproduce it. For an idea that spans projects, open it on{' '}
          <External href={career.contact.issues} size="sm">
            the hub
          </External>
          .
        </Text>
      </Section>
    </>
  );
}
