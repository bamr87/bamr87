// Markdown from the repo (pages/profile, pages/posts, the hub's docs) rendered
// in the page. marked turns it into HTML and DOMPurify strips anything
// executable, so a post an agent drafted can never carry a script past the
// page's CSP either. A link to a path on this site ("/contact") is routed
// in-app and carries the base path; every other link opens in a new tab.
//
// A document that comes from another repo (a README in the repo app) passes
// `foreign`: its relative links resolve against where the file lives on
// GitHub, and its images become links, because this page loads images from
// its own origin only and a README's are somewhere else.
//
// A hub document (the Docs page) passes `rewrite`: it decides where each link
// and image goes (lib/docLinks.ts), and `anchors` gives every heading the id
// GitHub would, prefixed so no heading can shadow a global, and makes '#'
// links scroll to it; `onHeadings` hands the page its outline.
//
// `format="html"` takes HTML instead of Markdown: a page Sphinx built (the
// Python API reference). It is sanitized the same way; its own ids are kept,
// with the same prefix, and its outline is its sections and the classes and
// functions it documents.
//
// A ```mermaid block is drawn, on every page that shows Markdown (lib/diagrams.ts).
import { useEffect, useMemo, useState, type MouseEvent } from 'react';
import { useNavigate } from 'react-router';
import { Typography } from '@mantine/core';
import DOMPurify from 'dompurify';
import { marked } from 'marked';
import { BASENAME } from '../api/backend';
import { drawDiagrams, hasDiagram } from '../lib/diagrams';
import { headingSlug } from '../lib/docLinks';
import classes from './Markdown.module.css';

const internal = (href: string) => href.startsWith('/') && !href.startsWith('//');

/** The prefix of a heading's id: `#1-mission` is the element `md-1-mission`. */
export const ANCHOR_PREFIX = 'md-';

export interface Heading {
  level: number;
  text: string;
  /** The anchor a link names (#<slug>); the element's id is ANCHOR_PREFIX + slug. */
  slug: string;
}

export interface Rewrite {
  /** An <a href> → an in-app route (`to`), a URL opened in a new tab (`href`), a heading of this document (`anchor`), or null to leave it as written. */
  link?: (href: string) => { to: string } | { href: string } | { anchor: string } | null;
  /** An <img src> → the URL to load (`src`, with its size where known), or a link to show in its place (`href`, null for plain text). */
  image?: (src: string) => { src: string; width?: number; height?: number } | { href: string | null };
  /** Give every heading an id and make '#' links scroll to it. */
  anchors?: boolean;
  onHeadings?: (headings: Heading[]) => void;
}

function scrollToAnchor(id: string): boolean {
  const el = document.getElementById(ANCHOR_PREFIX + id) ?? document.getElementById(ANCHOR_PREFIX + id.toLowerCase());
  el?.scrollIntoView({ block: 'start' });
  return Boolean(el);
}

export function Markdown({ source, foreign, rewrite, format = 'markdown' }: { source: string; foreign?: { base: string }; rewrite?: Rewrite; format?: 'markdown' | 'html' }) {
  const navigate = useNavigate();
  const { html: written, headings } = useMemo(() => {
    let raw = format === 'html' ? source : (marked.parse(source, { gfm: true, async: false }) as string);
    if (format === 'html' && rewrite?.anchors) {
      // Sphinx names its own anchors (module-x, a section's slug, tools.fleetcore.apps.launcher): keep them,
      // prefixed before sanitizing, in an inert parse, because DOMPurify drops an id that names a DOM property
      // (a section called "attributes" or "title").
      const inert = new DOMParser().parseFromString(raw, 'text/html');
      inert.querySelectorAll('[id]').forEach((el) => el.setAttribute('id', ANCHOR_PREFIX + el.getAttribute('id')));
      raw = inert.body.innerHTML;
    }
    const doc = new DOMParser().parseFromString(DOMPurify.sanitize(raw), 'text/html');
    const outline: Heading[] = [];
    if (rewrite?.anchors && format === 'html') {
      doc.querySelectorAll('h2, h3, dl.py > dt.sig[id]').forEach((el) => {
        const id = (el.matches('dt') ? el.id : el.closest('section[id]')?.id) ?? '';
        if (!id) return;
        // A member of a class (a method inside its dl) is left out: the outline lists the module's own names.
        if (el.matches('dt') && el.parentElement?.parentElement?.closest('dl.py')) return;
        const name = el.matches('dt') ? (el.querySelector('.sig-name')?.textContent ?? el.textContent ?? '') : (el.textContent ?? '');
        outline.push({ level: el.matches('dt') ? 3 : Number(el.tagName.slice(1)), text: name.replace(/¶/g, '').trim(), slug: id.slice(ANCHOR_PREFIX.length) });
      });
    } else if (rewrite?.anchors) {
      const seen = new Map<string, number>();
      doc.querySelectorAll('h1, h2, h3, h4, h5, h6').forEach((h) => {
        const text = (h.textContent ?? '').trim();
        const slug = headingSlug(text, seen);
        h.setAttribute('id', ANCHOR_PREFIX + slug);
        outline.push({ level: Number(h.tagName.slice(1)), text, slug });
      });
    }
    if (foreign) {
      const resolve = (ref: string): string | null => {
        try {
          const url = new URL(ref, foreign.base);
          return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null;
        } catch {
          return null;
        }
      };
      doc.querySelectorAll('img').forEach((img) => {
        const href = resolve(img.getAttribute('src') ?? '');
        const label = img.getAttribute('alt') || 'image';
        const a = doc.createElement('a');
        a.textContent = `[${label}]`;
        if (href) a.setAttribute('href', href);
        img.replaceWith(a);
      });
      doc.querySelectorAll('a[href]').forEach((a) => {
        const href = a.getAttribute('href') ?? '';
        if (href.startsWith('#')) {
          a.removeAttribute('href'); // an in-document anchor has no target in this page
          return;
        }
        const abs = resolve(href);
        if (abs) a.setAttribute('href', abs);
        else a.removeAttribute('href');
      });
    }
    if (rewrite?.image) {
      doc.querySelectorAll('img').forEach((img) => {
        const r = rewrite.image!(img.getAttribute('src') ?? '');
        if ('src' in r) {
          img.setAttribute('src', r.src);
          // Its size keeps its room before it loads, so nothing below it moves (a heading a link named stays put).
          if (r.width && r.height) {
            img.setAttribute('width', String(r.width));
            img.setAttribute('height', String(r.height));
          }
          img.setAttribute('loading', 'lazy');
          return;
        }
        const a = doc.createElement('a');
        a.textContent = `[${img.getAttribute('alt') || 'image'}]`;
        if (r.href) a.setAttribute('href', r.href);
        img.replaceWith(a);
      });
    }
    const inApp = (a: Element, to: string) => {
      a.setAttribute('href', `${BASENAME}${to}`);
      a.setAttribute('data-internal', to);
    };
    const newTab = (a: Element, href: string) => {
      a.setAttribute('href', href);
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer');
    };
    const anchor = (a: Element, id: string) => {
      a.setAttribute('href', `#${id}`);
      a.setAttribute('data-anchor', id);
    };
    doc.querySelectorAll('a[href]').forEach((a) => {
      const href = a.getAttribute('href') ?? '';
      const r = rewrite?.link?.(href) ?? null;
      if (r && 'to' in r) inApp(a, r.to);
      else if (r && 'href' in r) newTab(a, r.href);
      else if (r && 'anchor' in r) anchor(a, r.anchor);
      else if (href.startsWith('#')) {
        if (rewrite?.anchors) anchor(a, href.slice(1));
      } else if (internal(href)) inApp(a, href);
      else newTab(a, href);
    });
    return { html: doc.body.innerHTML, headings: outline };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `rewrite` is rebuilt by its page with what it reads; the source and base decide the render
  }, [source, format, foreign?.base, rewrite?.link, rewrite?.image, rewrite?.anchors]);

  const [drawn, setDrawn] = useState({ of: '', html: '' });
  useEffect(() => {
    if (!hasDiagram(written)) return undefined;
    let live = true;
    drawDiagrams(written, classes.diagram)
      .then((html) => live && setDrawn({ of: written, html }))
      .catch((e: unknown) => console.warn('The diagrams of this page stay as text:', e)); // the chunk did not load
    return () => {
      live = false;
    };
  }, [written]);
  const html = drawn.of === written ? drawn.html || written : written;

  const onHeadings = rewrite?.onHeadings;
  useEffect(() => {
    onHeadings?.(headings);
  }, [headings, onHeadings]);

  // A link that named a heading (#anchor, or /documentation/x#anchor) lands on it once the document is on the page.
  // After the shell's own scroll to the top, which runs after this effect when the page changes.
  const anchors = Boolean(rewrite?.anchors);
  useEffect(() => {
    if (!anchors || !window.location.hash) return;
    const id = decodeURIComponent(window.location.hash.slice(1));
    const t = window.setTimeout(() => scrollToAnchor(id), 60);
    return () => window.clearTimeout(t);
  }, [html, anchors]);

  const onClick = (e: MouseEvent<HTMLDivElement>) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    const target = e.target as HTMLElement;
    const hash = target.closest('a[data-anchor]');
    if (hash) {
      const id = hash.getAttribute('data-anchor') ?? '';
      if (scrollToAnchor(id)) {
        e.preventDefault();
        window.history.replaceState(window.history.state, '', `#${encodeURIComponent(id)}`);
      }
      return;
    }
    const a = target.closest('a[data-internal]');
    if (!a) return;
    e.preventDefault();
    navigate(a.getAttribute('data-internal') ?? '/');
  };

  return (
    <Typography>
      {/* eslint-disable-next-line react/no-danger -- sanitized above */}
      <div onClick={onClick} dangerouslySetInnerHTML={{ __html: html }} />
    </Typography>
  );
}
