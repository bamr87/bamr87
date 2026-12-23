// A long-form page as a slide deck: arrow keys, Home and End while the deck has
// focus, a picker to jump, full screen to present. ?slide= is the slide, from 1.
import { useMemo, type KeyboardEvent } from 'react';
import { useSearchParams } from 'react-router';
import { ActionIcon, Button, Group, Paper, Progress, Select, Text, Title } from '@mantine/core';
import { useFullscreenElement } from '@mantine/hooks';
import { IconArrowLeft, IconArrowRight, IconMaximize, IconMinimize } from '@tabler/icons-react';
import { Markdown } from '../components/Markdown';
import { slidesOf } from './careerView';
import css from './ProfilePage.module.css';

export function ProfileSlides({ title, markdown }: { title: string; markdown: string }) {
  const slides = useMemo(() => slidesOf(title, markdown), [title, markdown]);
  const [params, setParams] = useSearchParams();
  const { ref, toggle, fullscreen } = useFullscreenElement<HTMLDivElement>();
  const last = slides.length - 1;
  const at = Math.min(last, Math.max(0, (Number(params.get('slide')) || 1) - 1));
  const go = (i: number) => {
    const next = Math.min(last, Math.max(0, i));
    setParams(next ? { view: 'slides', slide: String(next + 1) } : { view: 'slides' }, {
      replace: true,
    });
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const to = {
      ArrowRight: at + 1,
      PageDown: at + 1,
      ArrowLeft: at - 1,
      PageUp: at - 1,
      Home: 0,
      End: last,
    }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    e.stopPropagation();
    go(to);
  };
  const slide = slides[at];
  if (!slide) return null;
  return (
    <>
      <Group justify="space-between" mb="sm" gap="xs" wrap="wrap">
        <Select
          size="xs"
          aria-label="Jump to a slide"
          value={String(at)}
          onChange={(v) => v !== null && go(Number(v))}
          allowDeselect={false}
          w={280}
          data={slides.map((s, i) => ({ value: String(i), label: `${i + 1}. ${s.title}` }))}
        />
        <Text size="xs" c="dimmed">
          Click the slide, then use the arrow keys.
        </Text>
      </Group>
      <Paper
        ref={ref}
        withBorder
        p="xl"
        radius="md"
        className={css.slide}
        tabIndex={0}
        role="region"
        aria-roledescription="slide deck"
        aria-label={`${title} slides`}
        onKeyDown={onKey}
        data-slide={at + 1}
      >
        <div className={css.slideBody} aria-live="polite">
          <Title order={2} mb="md">
            {slide.title}
          </Title>
          <Markdown source={slide.markdown} />
        </div>
        <Progress
          value={(100 * (at + 1)) / slides.length}
          size="xs"
          mt="lg"
          aria-label={`Slide ${at + 1} of ${slides.length}`}
        />
        <Group justify="space-between" mt="sm">
          <Button
            size="xs"
            variant="default"
            leftSection={<IconArrowLeft size={14} />}
            disabled={at === 0}
            onClick={() => go(at - 1)}
          >
            Previous
          </Button>
          <Group gap="xs">
            <Text size="sm" c="dimmed">
              {at + 1} / {slides.length}
            </Text>
            <ActionIcon
              variant="default"
              onClick={() => void toggle()}
              aria-label={fullscreen ? 'Leave full screen' : 'Present full screen'}
            >
              {fullscreen ? <IconMinimize size={15} /> : <IconMaximize size={15} />}
            </ActionIcon>
          </Group>
          <Button
            size="xs"
            variant="default"
            rightSection={<IconArrowRight size={14} />}
            disabled={at === last}
            onClick={() => go(at + 1)}
          >
            Next
          </Button>
        </Group>
      </Paper>
    </>
  );
}
