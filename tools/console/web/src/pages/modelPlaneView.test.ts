// modelPlaneView.ts holds the rules the Models page applies to /api/model-plane
// (fleet-model-plane-view/v1): the four headline numbers, the size of each set
// and how much of it is on disk, every profile state counted (a zero is an
// answer), the model filters, the Hub link at a pinned commit, the tones of a
// state, a disk and a runtime, and how a score reads. The fixture is a trimmed
// copy of the plane's own document on the x870e node.
import { describe, expect, it } from 'vitest';
import {
  diskTone,
  filterModels,
  findingTone,
  gb,
  headline,
  hubUrl,
  isTab,
  options,
  runtimeTone,
  score,
  servers,
  setExtra,
  setRows,
  space,
  stateRows,
  stateTone,
  type PlaneDoc,
  type PlaneModel,
} from './modelPlaneView';

const SHA = '0123456789abcdef0123456789abcdef01234567';
const MODELS: PlaneModel[] = [
  {
    id: 'qwen3-8b',
    capability: 'chat',
    repo: 'Qwen/Qwen3-8B-GGUF',
    revision: SHA,
    runtime: 'llama-server',
    sets: ['core', 'legal'],
    disk: 'present',
    bytes: 5e9,
    consumers: ['law-ai'],
  },
  {
    id: 'gpt-oss-20b',
    capability: 'reason',
    repo: 'openai/gpt-oss-20b',
    revision: 'main',
    runtime: 'llama-server',
    sets: ['legal'],
    disk: 'absent',
    bytes: 12e9,
    consumers: [],
  },
  {
    id: 'whisper',
    capability: 'asr',
    repo: 'Systran/faster-whisper-small',
    runtime: 'speaches',
    sets: ['media'],
    disk: 'partial',
    bytes: 1e9,
    consumers: ['bash-365'],
  },
];
const DOC: PlaneDoc = {
  schema: 'fleet-model-plane-view/v1',
  available: true,
  plane: {
    node: 'x870e',
    runtimes: {
      ollama: { kind: 'server', status: 'active', answering: true, served: ['llama3'] },
      'llama-server': {
        kind: 'server',
        status: 'active',
        answering: false,
        served: ['qwen3-8b', 'gpt-oss-20b'],
      },
      transformers: { kind: 'library', status: 'active', answering: null, served: [] },
    },
    models: MODELS,
    repos: [
      { repo: 'law-ai', state: 'conflict' },
      { repo: 'bash-365', state: 'aligned' },
      { repo: 'x', state: 'env' },
    ],
    findings: [{ level: 'warn', rule: 'fit', message: 'gpt-oss-20b needs the card alone' }],
    summary: { models: 3, present: 1, bytes: 18e9, bytes_on_disk: 5e9 },
  },
  unloadable: [{ runtime: 'llama-server', model: 'gpt-oss-20b', disk: 'absent', bytes: 12e9 }],
};

describe('headline', () => {
  it('counts the store, the servers that answer, the aligned repos and what needs attention', () => {
    expect(headline(DOC)).toEqual({
      present: 1,
      models: 3,
      bytesOnDisk: 5e9,
      bytes: 18e9,
      answering: 1,
      servers: 2,
      silent: ['llama-server'],
      aligned: 1,
      repos: 3,
      attention: 2,
    });
  });
  it('counts from the models when the summary is missing', () => {
    const h = headline({ available: true, plane: { models: MODELS } });
    expect([h.present, h.models, h.servers, h.attention]).toEqual([1, 3, 0, 0]);
  });
});

describe('servers', () => {
  it('keeps the servers and never asks a library', () => {
    expect(servers(DOC.plane).map(([n]) => n)).toEqual(['ollama', 'llama-server']);
  });
});

describe('setRows', () => {
  it('sums each set, counts a model in every set it is in, and puts the largest first', () => {
    expect(setRows(MODELS)).toEqual([
      { set: 'legal', gb: 17, disk_gb: 5, models: 2, bytes: 17e9 },
      { set: 'core', gb: 5, disk_gb: 5, models: 1, bytes: 5e9 },
      { set: 'media', gb: 1, disk_gb: 0, models: 1, bytes: 1e9 },
    ]);
  });
  it('says a set under 0.1 GB in MB too, since its bar prints one decimal', () => {
    expect(setExtra({ gb: 17, disk_gb: 5, bytes: 17e9 })).toBe(' GB · 5 on disk');
    expect(setExtra({ gb: 0.0057, disk_gb: 0, bytes: 5.73e6 })).toBe(' GB (5.7 MB) · 0 on disk');
  });
});

describe('stateRows', () => {
  it("shows every state in the plane's order, zeros included, and an unknown one after", () => {
    const rows = stateRows([...(DOC.plane?.repos ?? []), { repo: 'y', state: 'new-state' }]);
    expect(rows.map((r) => [r.state, r.count])).toEqual([
      ['aligned', 1],
      ['env', 1],
      ['change', 0],
      ['conflict', 1],
      ['optional', 0],
      ['new-state', 1],
    ]);
  });
});

describe('filterModels and options', () => {
  it('keeps a model only when every filter matches', () => {
    expect(filterModels(MODELS, { set: 'legal' }).map((m) => m.id)).toEqual([
      'qwen3-8b',
      'gpt-oss-20b',
    ]);
    expect(filterModels(MODELS, { set: 'legal', disk: 'absent' }).map((m) => m.id)).toEqual([
      'gpt-oss-20b',
    ]);
    expect(filterModels(MODELS, { runtime: 'speaches', capability: 'chat' })).toEqual([]);
  });
  it('searches the id, the repository and the repos that use it', () => {
    expect(filterModels(MODELS, { q: 'LAW-AI' }).map((m) => m.id)).toEqual(['qwen3-8b']);
    expect(filterModels(MODELS, { q: 'systran' }).map((m) => m.id)).toEqual(['whisper']);
    expect(filterModels(MODELS, { q: '  ' })).toHaveLength(3);
  });
  it('lists the distinct values of a field, sorted, flattening a list', () => {
    expect(options(MODELS, (m) => m.sets)).toEqual(['core', 'legal', 'media']);
    expect(options(MODELS, (m) => m.runtime)).toEqual(['llama-server', 'speaches']);
  });
});

describe('formatting', () => {
  it('reads bytes as the plane prints them', () => {
    expect([gb(5e9), gb(null), space(2.5e12), space(4e11), space(undefined)]).toEqual([
      '5.0',
      '—',
      '2.5 TB',
      '400.0 GB',
      '—',
    ]);
    expect([gb(5.73e6), gb(0), gb(9.5e7)]).toEqual(['0.0057', '0.0', '0.095']);
    expect(setRows([{ id: 'ttm', sets: ['forecast'], bytes: 5.73e6, disk: 'absent' }])[0].gb).toBe(
      0.0057
    );
  });
  it('links the Hub at a pinned commit, else the repository', () => {
    expect(hubUrl(MODELS[0])).toBe(`https://huggingface.co/Qwen/Qwen3-8B-GGUF/tree/${SHA}`);
    expect(hubUrl(MODELS[1])).toBe('https://huggingface.co/openai/gpt-oss-20b');
    expect(hubUrl({ repo: undefined, revision: SHA })).toBeNull();
  });
  it('reads a score to three places, a recorded object by its value, and nothing as a dash', () => {
    expect([
      score(0.81234),
      score({ value: 0.5 }),
      score(null),
      score(undefined),
      score('skipped'),
    ]).toEqual(['0.812', '0.500', '—', '—', 'skipped']);
  });
});

describe('tones', () => {
  it('marks a state, a disk, a finding and a runtime', () => {
    expect(['aligned', 'env', 'change', 'conflict', 'optional'].map(stateTone)).toEqual([
      'good',
      'warn',
      'warn',
      'crit',
      'info',
    ]);
    expect(['present', 'partial', 'absent', undefined].map(diskTone)).toEqual([
      'good',
      'warn',
      'info',
      'info',
    ]);
    expect(['error', 'warn', 'info'].map(findingTone)).toEqual(['crit', 'warn', 'info']);
    const rt = DOC.plane?.runtimes ?? {};
    expect([
      runtimeTone(rt.ollama),
      runtimeTone(rt['llama-server']),
      runtimeTone(rt.transformers),
      runtimeTone(undefined),
    ]).toEqual(['good', 'crit', 'info', 'info']);
  });
  it('knows its tabs', () => {
    expect([isTab('repos'), isTab('nope'), isTab(null)]).toEqual([true, false, false]);
  });
});
