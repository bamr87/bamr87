// About, Experience, Services and Contact, each three ways: Explore (the facts
// of _data/career.yml, interactive), Read (the long form, pages/profile/<slug>.md,
// which prints) and Slides (the long form cut at its headings). ?view= says which,
// so any of them can be linked. A fleet with no career.yml has Read and Slides.
import type { ComponentType } from 'react';
import { useSearchParams } from 'react-router';
import { Button, SegmentedControl, Text } from '@mantine/core';
import { IconPrinter } from '@tabler/icons-react';
import type { Career } from '../api/careerTypes';
import { useData, useSitePage } from '../api/hooks';
import { Markdown } from '../components/Markdown';
import { External, Load, PageHeader } from '../components/ui';
import { gh } from '../lib/links';
import u from '../styles/utils.module.css';
import { AboutExplore } from './ProfileAbout';
import { ContactExplore } from './ProfileContact';
import { ExperienceExplore } from './ProfileExperience';
import { ServicesExplore } from './ProfileServices';
import { ProfileSlides } from './ProfileSlides';

const EXPLORE: Record<string, ComponentType<{ career: Career }>> = {
  about: AboutExplore,
  experience: ExperienceExplore,
  services: ServicesExplore,
  contact: ContactExplore,
};

export function ProfilePage({ slug }: { slug: string }) {
  const page = useSitePage(slug);
  const career = useData<Career>('career');
  const [params, setParams] = useSearchParams();
  const Explore = EXPLORE[slug];
  const canExplore = Boolean(Explore) && !career.isError;
  const asked = params.get('view');
  const view = asked === 'read' || asked === 'slides' ? asked : canExplore ? 'explore' : 'read';
  const show = (v: string) => setParams(v === 'explore' ? {} : { view: v }, { replace: true });
  return (
    <Load q={page} rows={8}>
      {(p) => (
        <>
          <PageHeader
            title={p.title}
            description={p.description}
            actions={
              <>
                <SegmentedControl
                  size="xs"
                  value={view}
                  onChange={show}
                  aria-label={`How to show ${p.title}`}
                  data={[
                    ...(canExplore ? [{ label: 'Explore', value: 'explore' }] : []),
                    { label: 'Read', value: 'read' },
                    { label: 'Slides', value: 'slides' },
                  ]}
                />
                <External href={gh.hubFile(`pages/profile/${p.slug}.md`)} size="xs">
                  edit
                </External>
              </>
            }
          />
          {view === 'explore' ? (
            <Load q={career} rows={8}>
              {(c) => <Explore career={c} />}
            </Load>
          ) : null}
          {view === 'slides' ? <ProfileSlides title={p.title} markdown={p.markdown} /> : null}
          {view === 'read' ? (
            <div className={u.prose}>
              <Text size="sm" c="dimmed" component="div" mb="sm" data-noprint>
                {Math.max(1, Math.round(p.markdown.split(/\s+/).length / 200))} min read{' '}
                <Button
                  size="compact-xs"
                  variant="default"
                  ml="xs"
                  leftSection={<IconPrinter size={13} />}
                  onClick={() => window.print()}
                >
                  Print
                </Button>
              </Text>
              <Markdown source={p.markdown} />
            </div>
          ) : null}
        </>
      )}
    </Load>
  );
}
