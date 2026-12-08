// Stick to bottom (Agent Chat UI's use-stick-to-bottom, A28), without the dependency: the message list follows
// the newest token while the person is at the bottom, stops following the moment they scroll up, and offers
// "Scroll to bottom" until they are back. Growth is watched with a ResizeObserver on the content, so a code block
// highlighting late, an image loading or a tool card expanding keeps the view pinned too.
import { useCallback, useEffect, useRef, useState } from 'react';

/** How close to the bottom still counts as at the bottom, in pixels. */
const SLACK = 24;

export function useStickToBottom(resetKey: unknown) {
  const viewport = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const lastTop = useRef(0);
  const [atBottom, setAtBottom] = useState(true);

  const measure = useCallback(() => {
    const v = viewport.current;
    if (!v) return;
    const bottom = v.scrollHeight - v.scrollTop - v.clientHeight <= SLACK;
    // Only the person scrolls up: following the content always moves down, so an upward move is theirs.
    if (bottom) stick.current = true;
    else if (v.scrollTop < lastTop.current) stick.current = false;
    lastTop.current = v.scrollTop;
    setAtBottom(bottom);
  }, []);

  const toBottom = useCallback((smooth: boolean) => {
    const v = viewport.current;
    if (!v) return;
    stick.current = true;
    v.scrollTo({ top: v.scrollHeight, behavior: smooth ? 'smooth' : 'auto' });
  }, []);

  useEffect(() => {
    const c = content.current;
    if (!c || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      if (stick.current) toBottom(false);
      else measure();
    });
    observer.observe(c);
    return () => observer.disconnect();
  }, [toBottom, measure]);

  // Another thread opens at its newest message.
  useEffect(() => {
    toBottom(false);
  }, [resetKey, toBottom]);

  const scrollToBottom = useCallback(() => toBottom(true), [toBottom]);
  return { viewport, content, atBottom, onScroll: measure, scrollToBottom };
}
