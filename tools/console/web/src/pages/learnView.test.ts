// learnView.ts holds how the learning engine's numbers read on the page: an
// estimate is its mean with the interval, in whole percent; a backlog is its
// open count and the weeks it takes to land; each advice has its tone (file is
// fine, slow a warning, hold the loudest, unread a note); a learning key
// belongs to the loop of the index that lists it; the plan's slots stay in
// 1–20; and the lake's path shows only its file name. Shapes are trimmed
// copies of real /api/learn and /api/orchestration answers.
import { describe, expect, it } from 'vitest';
import type { LoopRecord } from '../api/orchestrationTypes';
import { adviceText, adviceTone, backlogText, clampSlots, estimateText, keyToLoop, lakeName, share, skillText } from './learnView';

describe('numbers', () => {
  it('writes a share as a whole percent', () => {
    expect(share(0.5455)).toBe('55%');
    expect(share(0)).toBe('0%');
    expect(share(1)).toBe('100%');
    expect(share(null)).toBe('—');
  });

  it('writes an estimate as its mean and interval', () => {
    expect(estimateText({ mean: 0.5455, low: 0.2153, high: 0.8555 })).toBe('55% [22–86%]');
    expect(estimateText(null)).toBe('—');
  });

  it('writes a backlog as its open count and weeks, and says when nothing lands', () => {
    expect(backlogText({ open: 33, landed_per_week: 0.25, weeks: 132, advice: 'hold' })).toBe('33 open · 132 wk');
    expect(backlogText({ open: 3, landed_per_week: 0, weeks: null, advice: 'hold' })).toBe('3 open · no landings');
    expect(backlogText({ open: 0, landed_per_week: 0.25, weeks: 0, advice: 'file' })).toBe('0 open · 0 wk');
    expect(backlogText({ open: 0, landed_per_week: 0, weeks: null, advice: 'file' })).toBe('0 open · 0 wk');
  });

  it('writes the replay’s skill signed, with its verdict', () => {
    const base = { loop: 'x', scored: 2, arms: 3, brier_arm: 0.2, brier_loop: 0.25, enough: true };
    expect(skillText({ ...base, skill: 0.2, verdict: 'the arm estimate predicts better than the loop average' })).toBe('skill +0.20 · the arm estimate predicts better than the loop average');
    expect(skillText({ ...base, skill: null, verdict: 'one arm: nothing to choose between' })).toBe('skill n/a · one arm: nothing to choose between');
    expect(skillText(null)).toBe('—');
  });
});

describe('advice', () => {
  it('tones each advice', () => {
    expect(adviceTone('file')).toBe('good');
    expect(adviceTone('slow')).toBe('warn');
    expect(adviceTone('hold')).toBe('crit');
    expect(adviceTone('unread')).toBe('info');
    expect(adviceTone('something new')).toBe('info');
  });

  it('says what each advice means', () => {
    expect(adviceText('hold')).toMatch(/^hold:/);
    expect(adviceText('unread')).toMatch(/not stored/);
    expect(adviceText('other')).toBe('other');
  });
});

describe('keyToLoop', () => {
  const rec = (id: string, keys: string[]): LoopRecord => ({
    id, title: `${id} title`, kind: 'scheduled', ai: true, workflow: null, entry: null, doc: null, blocks: [], console: null,
    schedule: { key: null, contract: null, workflow: null, human: null }, switches: [], agents: [], models: [],
    budget: { call_sites: {}, per_run_usd: null }, learning: { keys, mode: 'shadow' }, graph_node: null, findings: [],
  });

  it('maps each learning key to the loop that lists it', () => {
    const m = keyToLoop([rec('fleet-pulse', ['fleet-doctor', 'doctor-fix']), rec('repo-scout', ['repo-scout']), rec('drift-check', [])]);
    expect(m.get('fleet-doctor')).toEqual({ id: 'fleet-pulse', title: 'fleet-pulse title' });
    expect(m.get('doctor-fix')?.id).toBe('fleet-pulse');
    expect(m.get('repo-scout')?.id).toBe('repo-scout');
    expect(m.size).toBe(3);
  });

  it('keeps the first loop when two claim one key, and is empty without the index', () => {
    expect(keyToLoop([rec('a', ['k']), rec('b', ['k'])]).get('k')?.id).toBe('a');
    expect(keyToLoop(undefined).size).toBe(0);
  });
});

describe('inputs', () => {
  it('keeps the slots in 1–20, five when unreadable', () => {
    expect(clampSlots(7)).toBe(7);
    expect(clampSlots('12')).toBe(12);
    expect(clampSlots(0)).toBe(1);
    expect(clampSlots(99)).toBe(20);
    expect(clampSlots('')).toBe(5);
    expect(clampSlots('abc')).toBe(5);
  });

  it('shows the lake by its file name only', () => {
    expect(lakeName('/home/someone/repo/.dash-lake/fleet.sqlite')).toBe('fleet.sqlite');
    expect(lakeName('C:\\lake\\fleet.sqlite')).toBe('fleet.sqlite');
    expect(lakeName(undefined)).toBe('local lake');
  });
});
