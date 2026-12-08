import { describe, expect, it } from 'vitest';
import type { AssistBrief } from '../api/types';
import { briefFor, jobQuestion, prQuestion } from './briefs';

const B = (id: string, ...paths: string[]): AssistBrief => ({ id, section: 'S', title: id, paths, asks: [`${id}?`] });
const BRIEFS = [B('harnesses', '/harnesses'), B('harness-health', '/harnesses/health'), B('projects', '/projects'), B('prs', '/prs')];

describe('briefFor', () => {
  it('takes the longest whole-segment prefix, as assist_briefs.brief_for does', () => {
    expect(briefFor('/harnesses/health', BRIEFS)?.id).toBe('harness-health');
    expect(briefFor('/harnesses', BRIEFS)?.id).toBe('harnesses');
    expect(briefFor('/harnesses/', BRIEFS)?.id).toBe('harnesses');
    expect(briefFor('/projects/zer0-mistakes', BRIEFS)?.id).toBe('projects');
  });

  it('ignores the query and the hash, and matches whole segments only', () => {
    expect(briefFor('/prs?pr=bamr87%2Fbamr87%231061', BRIEFS)?.id).toBe('prs');
    expect(briefFor('/prs#top', BRIEFS)?.id).toBe('prs');
    expect(briefFor('/prsx', BRIEFS)).toBeNull();
  });

  it('has nothing for a page with no brief, or before the briefs load', () => {
    expect(briefFor('/', BRIEFS)).toBeNull();
    expect(briefFor('/about', BRIEFS)).toBeNull();
    expect(briefFor('/prs', undefined)).toBeNull();
  });
});

describe('the questions an "Ask about this" button drafts', () => {
  it('asks why a red pull request is red, naming at most three checks, and what is left on a green one', () => {
    expect(prQuestion('o/app#7', ['ci', 'lint', 'build', 'docs'])).toBe(
      "Why does o/app#7 fail ci, lint, build? Is it this pull request's own change or its base, and what is the one fix?");
    expect(prQuestion('o/app#7', [])).toMatch(/^What is left before o\/app#7 merges/);
  });

  it('asks why a job failed, or what a finished one did', () => {
    expect(jobQuestion('3f2a', 'drift', 'failed')).toBe('Why did job 3f2a (drift) end failed, and what would fix it?');
    expect(jobQuestion('3f2a', 'drift', 'succeeded')).toMatch(/^What did job 3f2a \(drift\) do/);
  });
});
