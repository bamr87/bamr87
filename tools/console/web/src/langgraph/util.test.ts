// What the LangGraph chat decides without a browser (util.ts): stand-in tool results, the HITL schema guard and
// the decisions a review sends (an unchanged edit is an approval; edited arguments keep their JSON types), what a
// file becomes in a message and back, the thread list's labels, and the tool-result and interrupt helpers.
import { describe, expect, it, vi } from 'vitest';
import type { Interrupt, Message } from '@langchain/langgraph-sdk';
import {
  DO_NOT_RENDER_PREFIX, MAX_BINARY_FILE_BYTES, MAX_TEXT_FILE_BYTES, acceptedTypes, argText, argsChanged, asHitlRequest, attachmentKey,
  buildDecision, classifyFile, collectInterrupts, configFor, defaultDecision, editedArgs, editedContent, ensureToolCallsHaveResponses,
  formatBytes, hasCodeFence, isHttpUrl, keyValueRows, mayHaveMath, messageText, newId, parseFileMarker, parseResumeInput,
  parseToolContent, prettify, resumeFor, splitHumanContent, textFileBlock, threadLabel, truncateText,
} from './util';

const ai = (id: string, calls: { id?: string; name: string }[] = [], content = ''): Message =>
  ({ type: 'ai', id, content, tool_calls: calls.map((c) => ({ ...c, args: {} })) });
const tool = (id: string, callId: string): Message => ({ type: 'tool', id, tool_call_id: callId, content: 'ok' });
const human = (id: string, content: Message['content'] = 'hi'): Message => ({ type: 'human', id, content });

describe('newId', () => {
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
  it('uses randomUUID where the context has it', () => {
    vi.stubGlobal('crypto', { randomUUID: () => 'from-random-uuid', getRandomValues: () => { throw new Error('not called'); } });
    expect(newId()).toBe('from-random-uuid');
  });
  it('builds a v4 UUID from getRandomValues in an insecure context', () => {
    vi.stubGlobal('crypto', { getRandomValues: (a: Uint8Array) => a.fill(0xff) });
    expect(newId()).toMatch(UUID);
  });
});

describe('ensureToolCallsHaveResponses', () => {
  const id = () => 'x';
  it('answers each call of an AI message no tool message follows, with an id the page never renders', () => {
    const out = ensureToolCallsHaveResponses([human('h'), ai('a', [{ id: 'c1', name: 'fleet_status' }, { id: 'c2', name: 'loops' }])], id);
    expect(out).toEqual([
      { type: 'tool', tool_call_id: 'c1', id: `${DO_NOT_RENDER_PREFIX}x`, name: 'fleet_status', content: 'Successfully handled tool call.' },
      { type: 'tool', tool_call_id: 'c2', id: `${DO_NOT_RENDER_PREFIX}x`, name: 'loops', content: 'Successfully handled tool call.' },
    ]);
  });
  it('adds nothing when the calls were answered, or there were none', () => {
    expect(ensureToolCallsHaveResponses([ai('a', [{ id: 'c1', name: 't' }]), tool('t1', 'c1'), ai('b')], id)).toEqual([]);
    expect(ensureToolCallsHaveResponses([human('h'), ai('a')], id)).toEqual([]);
  });
  it('gives a call without an id an empty tool_call_id', () => {
    expect(ensureToolCallsHaveResponses([ai('a', [{ name: 't' }])], id)[0].tool_call_id).toBe('');
  });
});

describe('messageText', () => {
  it('is a string content as it is, and the text blocks of a list as paragraphs', () => {
    expect(messageText('plain')).toBe('plain');
    expect(messageText([{ type: 'text', text: 'Let me check.' }, { type: 'tool_use', id: 't' }, { type: 'text', text: 'Done.' }])).toBe('Let me check.\n\nDone.');
  });
  it('leaves out reasoning and anything that is not a text block', () => {
    expect(messageText([{ type: 'reasoning', reasoning: 'hmm' }, { type: 'text', text: 'answer' }, 'stray'])).toBe('answer');
  });
});

describe('files', () => {
  it('takes the listed text extensions always, up to 200 KB', () => {
    expect(classifyFile({ name: 'notes.MD', type: '', size: 10 }, false)).toEqual({ ok: true, kind: 'text' });
    expect(classifyFile({ name: 'fleet.yaml', type: 'application/yaml', size: MAX_TEXT_FILE_BYTES }, false)).toEqual({ ok: true, kind: 'text' });
    expect(classifyFile({ name: 'big.log', type: 'text/plain', size: MAX_TEXT_FILE_BYTES + 1 }, true)).toEqual({ ok: false, reason: 'size' });
  });
  it('takes images and PDFs only when the model has vision', () => {
    expect(classifyFile({ name: 'a.png', type: 'image/png', size: 10 }, false)).toEqual({ ok: false, reason: 'vision' });
    expect(classifyFile({ name: 'a.pdf', type: 'application/pdf', size: 10 }, false)).toEqual({ ok: false, reason: 'vision' });
    expect(classifyFile({ name: 'a.png', type: 'image/png', size: 10 }, true)).toEqual({ ok: true, kind: 'image' });
    expect(classifyFile({ name: 'a.pdf', type: 'application/pdf', size: 10 }, true)).toEqual({ ok: true, kind: 'pdf' });
    expect(classifyFile({ name: 'a.png', type: 'image/png', size: MAX_BINARY_FILE_BYTES + 1 }, true)).toEqual({ ok: false, reason: 'size' });
  });
  it('refuses any other type, and a name with no extension', () => {
    expect(classifyFile({ name: 'a.exe', type: 'application/octet-stream', size: 1 }, true)).toEqual({ ok: false, reason: 'type' });
    expect(classifyFile({ name: 'Makefile', type: '', size: 1 }, true)).toEqual({ ok: false, reason: 'type' });
    expect(classifyFile({ name: 'a.svg', type: 'image/svg+xml', size: 1 }, true)).toEqual({ ok: false, reason: 'type' });
  });
  it('offers images and PDFs in the picker only with vision', () => {
    expect(acceptedTypes(false)).toContain('.md');
    expect(acceptedTypes(false)).not.toContain('image/png');
    expect(acceptedTypes(true)).toContain('application/pdf');
  });
  it('dedupes by name and type', () => {
    expect(attachmentKey('a.txt', 'text/plain')).toBe(attachmentKey('a.txt', 'text/plain'));
    expect(attachmentKey('a.txt', 'text/plain')).not.toBe(attachmentKey('a.txt', ''));
  });
  it('sends a text file as the marker block the graph reads, and reads it back', () => {
    const block = textFileBlock('fleet.yml', 'a: 1\nb: 2');
    expect(block).toEqual({ type: 'text', text: '[[file:fleet.yml]]\n```\na: 1\nb: 2\n```' });
    expect(parseFileMarker(block.text)).toEqual({ name: 'fleet.yml', body: 'a: 1\nb: 2' });
  });
  it('keeps a body that has fences of its own, and an empty one', () => {
    const body = '# doc\n```sh\nls\n```\nend';
    expect(parseFileMarker(textFileBlock('doc.md', body).text)).toEqual({ name: 'doc.md', body });
    expect(parseFileMarker(textFileBlock('empty.txt', '').text)).toEqual({ name: 'empty.txt', body: '' });
  });
  it('makes a name that would break the marker safe', () => {
    expect(parseFileMarker(textFileBlock('a]]b\nc.txt', 'x').text)?.name).toBe('a__b_c.txt');
  });
  it('does not read the person\'s own words as a file', () => {
    expect(parseFileMarker('[[file:x]] is how files are sent')).toBeNull();
    expect(parseFileMarker('hello')).toBeNull();
  });
  it('formats sizes', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1536)).toBe('1.5 KB');
    expect(formatBytes(200 * 1024)).toBe('200 KB');
    expect(formatBytes(3 * 1024 * 1024)).toBe('3.0 MB');
  });
});

describe('splitHumanContent', () => {
  it('separates the words from text files, images and everything else', () => {
    const parts = splitHumanContent([
      { type: 'text', text: 'Read this' },
      textFileBlock('a.txt', 'héllo'),
      { type: 'image', mimeType: 'image/png', data: 'AAAA', metadata: { name: 'shot.png' } },
      { type: 'file', mimeType: 'application/pdf', data: 'BBBB', metadata: { filename: 'doc.pdf' } },
      { type: 'image_url', image_url: { url: 'https://example.com/x.png' } },
    ]);
    expect(parts.text).toBe('Read this');
    expect(parts.files).toEqual([{ name: 'a.txt', body: 'héllo', bytes: 6 }]);
    expect(parts.images).toEqual([{ name: 'shot.png', src: 'data:image/png;base64,AAAA' }]);
    expect(parts.others).toEqual([{ name: 'doc.pdf', kind: 'PDF' }, { name: 'https://example.com/x.png', kind: 'image link' }]);
  });
  it('accepts the snake_case block a Python server may store', () => {
    expect(splitHumanContent([{ type: 'image', mime_type: 'image/jpeg', base64: 'CC' }]).images).toEqual([{ name: 'image', src: 'data:image/jpeg;base64,CC' }]);
  });
  it('treats a string content as the words', () => {
    expect(splitHumanContent('just words')).toEqual({ text: 'just words', files: [], images: [], others: [] });
  });
});

describe('editedContent', () => {
  it('replaces the words and keeps every attachment (upstream dropped them)', () => {
    const file = textFileBlock('a.txt', 'x');
    const image = { type: 'image', mimeType: 'image/png', data: 'AA', metadata: { name: 'i.png' } };
    expect(editedContent([{ type: 'text', text: 'old' }, file, image], 'new')).toEqual([{ type: 'text', text: 'new' }, file, image]);
  });
  it('sends only the attachments when the words were cleared, and the words alone from a string', () => {
    const file = textFileBlock('a.txt', 'x');
    expect(editedContent([{ type: 'text', text: 'old' }, file], '  ')).toEqual([file]);
    expect(editedContent('old', 'new')).toEqual([{ type: 'text', text: 'new' }]);
  });
});

describe('threadLabel', () => {
  it('is the first message\'s words on one line, cut to the width', () => {
    expect(threadLabel({ thread_id: 't1', values: { messages: [{ type: 'human', content: 'What is\n  waiting on Amr?' }] } })).toBe('What is waiting on Amr?');
    expect(threadLabel({ thread_id: 't1', values: { messages: [{ type: 'human', content: 'x'.repeat(100) }] } }, 10)).toBe(`${'x'.repeat(9)}…`);
  });
  it('falls back to the first file\'s name, then to the thread id', () => {
    expect(threadLabel({ thread_id: 't1', values: { messages: [{ type: 'human', content: [textFileBlock('plan.md', 'x')] }] } })).toBe('plan.md');
    expect(threadLabel({ thread_id: 'abc-123', values: {} })).toBe('abc-123');
    expect(threadLabel({ thread_id: 'abc-123', values: [] })).toBe('abc-123');
    expect(threadLabel({ thread_id: 'abc-123' })).toBe('abc-123');
  });
});

describe('tool results', () => {
  it('reads an object or a list as JSON, anything else as text', () => {
    expect(parseToolContent('{"a": 1}')).toEqual({ kind: 'json', value: { a: 1 } });
    expect(parseToolContent(' [1, 2] ')).toEqual({ kind: 'json', value: [1, 2] });
    expect(parseToolContent('42')).toEqual({ kind: 'text', text: '42' });
    expect(parseToolContent('{"cut": "at the cap')).toEqual({ kind: 'text', text: '{"cut": "at the cap' });
    expect(parseToolContent([{ type: 'text', text: '{"b": true}' }])).toEqual({ kind: 'json', value: { b: true } });
  });
  it('cuts at 500 characters or 4 lines', () => {
    expect(truncateText('short')).toEqual({ text: 'short', truncated: false });
    expect(truncateText('x'.repeat(501))).toEqual({ text: `${'x'.repeat(500)}…`, truncated: true });
    expect(truncateText('1\n2\n3\n4\n5')).toEqual({ text: '1\n2\n3\n4\n…', truncated: true });
  });
  it('gives a key/value table its rows', () => {
    expect(keyValueRows({ a: 1 })).toEqual([['a', 1]]);
    expect(keyValueRows(['x', 'y'])).toEqual([['0', 'x'], ['1', 'y']]);
    expect(keyValueRows('plain')).toEqual([['value', 'plain']]);
  });
  it('links only http(s) URLs', () => {
    expect(isHttpUrl('https://github.com/bamr87')).toBe(true);
    expect(isHttpUrl('javascript:alert(1)')).toBe(false);
    expect(isHttpUrl('see https://x')).toBe(false);
    expect(isHttpUrl(3)).toBe(false);
  });
});

describe('interrupts', () => {
  const hitl = {
    action_requests: [{ name: 'create_issue', args: { title: 'x', labels: ['bug'], count: 2 }, description: 'Files an issue' }],
    review_configs: [{ action_name: 'create_issue', allowed_decisions: ['approve', 'edit', 'reject'] }],
  };
  it('drops breakpoint pseudo-interrupts and empty ones, and prefers the list', () => {
    const a: Interrupt = { id: 'a', value: hitl };
    expect(collectInterrupts({ when: 'breakpoint' }, [])).toEqual([]);
    expect(collectInterrupts(a, [])).toEqual([a]);
    expect(collectInterrupts([a, { id: 'b', value: 1 }], undefined)).toHaveLength(2);
    expect(collectInterrupts(a, [a, { id: 'c' }])).toEqual([a]);
    expect(collectInterrupts(undefined, undefined)).toEqual([]);
  });
  it('recognises the HITL payload in snake_case and camelCase', () => {
    const want = {
      actionRequests: [{ name: 'create_issue', args: { title: 'x', labels: ['bug'], count: 2 }, description: 'Files an issue' }],
      reviewConfigs: [{ actionName: 'create_issue', allowedDecisions: ['approve', 'edit', 'reject'] }],
    };
    expect(asHitlRequest(hitl)).toEqual(want);
    expect(asHitlRequest({
      actionRequests: [{ name: 'create_issue', args: { title: 'x', labels: ['bug'], count: 2 }, description: 'Files an issue' }],
      reviewConfigs: [{ actionName: 'create_issue', allowedDecisions: ['approve', 'edit', 'reject', 'respond'] }],
    })).toEqual(want);
  });
  it('is not fooled by something else', () => {
    expect(asHitlRequest('question?')).toBeNull();
    expect(asHitlRequest({ action_requests: [], review_configs: [] })).toBeNull();
    expect(asHitlRequest({ action_requests: [{ name: 'x' }], review_configs: [{ action_name: 'x', allowed_decisions: [] }] })).toBeNull();
    expect(asHitlRequest({ action_requests: [{ name: 'x', args: {} }], review_configs: [{ action_name: 'x' }] })).toBeNull();
  });
  it('finds an action\'s config by name, else by position', () => {
    const req = asHitlRequest({
      action_requests: [{ name: 'a', args: {} }, { name: 'b', args: {} }],
      review_configs: [{ action_name: 'b', allowed_decisions: ['reject'] }, { action_name: 'zz', allowed_decisions: ['approve'] }],
    });
    expect(req && configFor(req, 1)?.allowedDecisions).toEqual(['reject']);
    expect(req && configFor(req, 0)?.allowedDecisions).toEqual(['reject']);
  });
  it('selects approve, then reject, then edit', () => {
    expect(defaultDecision(['edit', 'reject', 'approve'])).toBe('approve');
    expect(defaultDecision(['edit', 'reject'])).toBe('reject');
    expect(defaultDecision(['edit'])).toBe('edit');
    expect(defaultDecision([])).toBeNull();
  });
});

describe('decisions', () => {
  const action = { name: 'create_issue', args: { title: 'Fix it', count: 2, labels: ['bug'], draft: false } };
  const all = ['approve', 'edit', 'reject'] as const;
  const start = { title: 'Fix it', count: '2', labels: '[\n  "bug"\n]', draft: 'false' };

  it('shows each argument as editable text', () => {
    expect(argText('Fix it')).toBe('Fix it');
    expect(argText(2)).toBe('2');
    expect(argText(null)).toBe('null');
    expect(argText(['bug'])).toBe('[\n  "bug"\n]');
    expect(argsChanged(action.args, start)).toBe(false);
    expect(argsChanged(action.args, { ...start, title: 'Fix it now' })).toBe(true);
  });
  it('sends an unchanged edit as an approval when approval is allowed', () => {
    expect(buildDecision('edit', { action, allowed: all, edited: start, reason: '' })).toEqual({ decision: { type: 'approve' } });
  });
  it('sends an unchanged edit as the edit when only edit is allowed', () => {
    expect(buildDecision('edit', { action, allowed: ['edit'], edited: start, reason: '' }))
      .toEqual({ decision: { type: 'edit', edited_action: { name: 'create_issue', args: action.args } } });
  });
  it('sends edited arguments with their JSON types, and strings as strings', () => {
    const edited = { title: '42', count: '3', labels: '["bug", "p1"]', draft: 'not json' };
    expect(editedArgs(action.args, edited)).toEqual({ title: '42', count: 3, labels: ['bug', 'p1'], draft: 'not json' });
    expect(buildDecision('edit', { action, allowed: all, edited, reason: '' })).toEqual({
      decision: { type: 'edit', edited_action: { name: 'create_issue', args: { title: '42', count: 3, labels: ['bug', 'p1'], draft: 'not json' } } },
    });
  });
  it('keeps an argument nobody touched exactly as it came', () => {
    expect(editedArgs(action.args, { title: 'New' })).toEqual({ ...action.args, title: 'New' });
  });
  it('needs a reason to reject, and sends it trimmed', () => {
    expect(buildDecision('reject', { action, allowed: all, edited: start, reason: '  ' })).toHaveProperty('error');
    expect(buildDecision('reject', { action, allowed: all, edited: start, reason: ' wrong repo ' })).toEqual({ decision: { type: 'reject', message: 'wrong repo' } });
  });
  it('refuses a decision the action does not allow', () => {
    expect(buildDecision('approve', { action, allowed: ['reject'], edited: start, reason: '' })).toHaveProperty('error');
  });
  it('answers one interrupt with the value, and one of several by its id', () => {
    const a: Interrupt = { id: 'a', value: 1 };
    const b: Interrupt = { id: 'b', value: 2 };
    expect(resumeFor([a], a, { decisions: [] })).toEqual({ decisions: [] });
    expect(resumeFor([a, b], b, 'yes')).toEqual({ b: 'yes' });
  });
  it('reads a typed answer as JSON when it parses, else as text', () => {
    expect(parseResumeInput(' {"ok": true} ')).toEqual({ value: { ok: true } });
    expect(parseResumeInput('go ahead')).toEqual({ value: 'go ahead' });
    expect(parseResumeInput('   ')).toBeNull();
  });
  it('prettifies a name for a heading', () => {
    expect(prettify('create_issue')).toBe('Create issue');
    expect(prettify('')).toBe('');
  });
});

describe('markdown hints', () => {
  it('loads the highlighter for a fenced block only', () => {
    expect(hasCodeFence('text\n```ts\nx\n```')).toBe(true);
    expect(hasCodeFence('inline `code` only')).toBe(false);
  });
  it('loads KaTeX for anything that may be math, not for a price', () => {
    expect(mayHaveMath('$$x^2$$')).toBe(true);
    expect(mayHaveMath('\\(a\\)')).toBe(true);
    expect(mayHaveMath('$x$')).toBe(true);
    expect(mayHaveMath('costs $ 5')).toBe(false);
  });
});
