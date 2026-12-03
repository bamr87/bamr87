// The LangGraph chat's pure logic (src/langgraph/, the LangChain page's server mode): what the components decide,
// kept apart from React so util.test.ts can hold it. Nothing here touches the DOM, the network or the stream.
//
// Most of it is the archived Agent Chat UI's behaviour (langchain-ai/agent-chat-ui), with the fixes the port
// spec asked for: an edit keeps its attachments, an unchanged edit is an approval, edited arguments go back
// with their JSON types, and a generic interrupt can be answered.
import type { Interrupt, Message, ToolMessage } from '@langchain/langgraph-sdk';

/** A stand-in message the chat sends but never shows (upstream's `do-not-render-` id prefix). */
export const DO_NOT_RENDER_PREFIX = 'do-not-render-';

export const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

// --- ids -------------------------------------------------------------------------------------------------------

/**
 * A random UUID. `crypto.randomUUID` exists only in a secure context, and a console reached over plain http on a
 * LAN address is not one; `getRandomValues` works everywhere, so the fallback builds a v4 UUID from it.
 */
export function newId(): string {
  const c = globalThis.crypto;
  if (typeof c.randomUUID === 'function') return c.randomUUID();
  const b = c.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

// --- messages --------------------------------------------------------------------------------------------------

/**
 * The tool messages a new turn must carry before the person's message: an AI message whose tool calls were never
 * answered (a run stopped or abandoned between the call and the tool) would make the model's provider refuse the
 * history, so each unanswered call gets a stand-in result the page does not show.
 */
export function ensureToolCallsHaveResponses(messages: readonly Message[], id: () => string = newId): ToolMessage[] {
  const out: ToolMessage[] = [];
  messages.forEach((m, i) => {
    if (m.type !== 'ai' || !m.tool_calls?.length) return;
    if (messages[i + 1]?.type === 'tool') return;
    for (const tc of m.tool_calls) {
      out.push({ type: 'tool', tool_call_id: tc.id ?? '', id: `${DO_NOT_RENDER_PREFIX}${id()}`, name: tc.name, content: 'Successfully handled tool call.' });
    }
  });
  return out;
}

/** A message's content as a list of blocks: a plain string is one text block. */
export function contentParts(content: unknown): unknown[] {
  if (typeof content === 'string') return content ? [{ type: 'text', text: content }] : [];
  return Array.isArray(content) ? content : [];
}

const textOfPart = (p: unknown): string | null => (isRecord(p) && p.type === 'text' && typeof p.text === 'string' ? p.text : null);

/**
 * What a model wrote: its text blocks, each a paragraph. Reasoning, tool-use and media blocks are not text; a
 * model that writes text around a tool call gets two paragraphs, not two sentences run together.
 */
export function messageText(content: unknown): string {
  if (typeof content === 'string') return content;
  return contentParts(content).map(textOfPart).filter((t): t is string => t !== null && t !== '').join('\n\n');
}

// --- attachments -------------------------------------------------------------------------------------------------

/** A content block the console sends in a person's message. */
export type TextBlock = { type: 'text'; text: string };
export type ImageBlock = { type: 'image'; mimeType: string; data: string; metadata: { name: string } };
export type PdfBlock = { type: 'file'; mimeType: 'application/pdf'; data: string; metadata: { filename: string } };
export type OutBlock = TextBlock | ImageBlock | PdfBlock;

/** The text files the model can read, attached as text in the message itself. */
export const TEXT_FILE_EXTENSIONS = ['.txt', '.md', '.json', '.yaml', '.yml', '.csv', '.log', '.py', '.ts', '.js', '.sh', '.toml'];
export const MAX_TEXT_FILE_BYTES = 200 * 1024;
/**
 * Images and PDFs travel base64 inside the run's input, so a ceiling keeps one drop from posting a run the size
 * of a video. The contract names no limit; this one is the page's own.
 */
export const MAX_BINARY_FILE_BYTES = 5 * 1024 * 1024;
export const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/gif', 'image/webp'];
export const PDF_TYPE = 'application/pdf';

export type FileKind = 'text' | 'image' | 'pdf';
export type FileVerdict = { ok: true; kind: FileKind } | { ok: false; reason: 'type' | 'size' | 'vision' };

const extension = (name: string) => {
  const dot = name.lastIndexOf('.');
  return dot > 0 ? name.slice(dot).toLowerCase() : '';
};

/**
 * Whether a file can go with the message, and as what. Text files always (the model reads them as text); images
 * and PDFs only when the pinned model has vision — a text-only model would get bytes it cannot read.
 */
export function classifyFile(file: { name: string; type: string; size: number }, vision: boolean): FileVerdict {
  if (TEXT_FILE_EXTENSIONS.includes(extension(file.name))) {
    return file.size > MAX_TEXT_FILE_BYTES ? { ok: false, reason: 'size' } : { ok: true, kind: 'text' };
  }
  const kind: FileKind | null = IMAGE_TYPES.includes(file.type) ? 'image' : file.type === PDF_TYPE ? 'pdf' : null;
  if (!kind) return { ok: false, reason: 'type' };
  if (!vision) return { ok: false, reason: 'vision' };
  return file.size > MAX_BINARY_FILE_BYTES ? { ok: false, reason: 'size' } : { ok: true, kind };
}

/** What the attach picker offers: the text extensions, and the image and PDF types when the model can read them. */
export const acceptedTypes = (vision: boolean): string => [...TEXT_FILE_EXTENSIONS, ...(vision ? [...IMAGE_TYPES, PDF_TYPE] : [])].join(',');

/** Two attachments are the same file when name and type match (upstream's dedupe rule). */
export const attachmentKey = (name: string, type: string): string => `${name}\u0000${type}`;

const FILE_MARKER = /^\[\[file:([^\]\n]+)\]\]\n```\n([\s\S]*)\n```$/;

/** A file name the marker can carry: no newline and no `]`, which would end the marker early. */
const markerName = (name: string) => name.replace(/[\r\n\]]/g, '_') || 'file';

/** A text file as the block the graph reads: a `[[file:<name>]]` line, then the body in a fence. */
export function textFileBlock(name: string, body: string): TextBlock {
  return { type: 'text', text: `[[file:${markerName(name)}]]\n\`\`\`\n${body}\n\`\`\`` };
}

/** The file a text block carries, or null when it is the person's own words. */
export function parseFileMarker(text: string): { name: string; body: string } | null {
  const m = FILE_MARKER.exec(text);
  return m ? { name: m[1], body: m[2] } : null;
}

export interface TextFile {
  name: string;
  body: string;
  bytes: number;
}

export interface HumanParts {
  /** The person's own words. */
  text: string;
  files: TextFile[];
  /** Images the page can show: base64 blocks and data: URLs only (the page loads no image from elsewhere). */
  images: { name: string; src: string }[];
  /** Everything else that is not text: PDFs, a remote image, a block the page does not know. */
  others: { name: string; kind: string }[];
}

const byteLength = (s: string) => new TextEncoder().encode(s).length;
const str = (v: unknown): string | undefined => (typeof v === 'string' && v ? v : undefined);

/** A person's message, taken apart: their words, the text files, the images and anything else that went with it. */
export function splitHumanContent(content: unknown): HumanParts {
  const out: HumanParts = { text: '', files: [], images: [], others: [] };
  const words: string[] = [];
  for (const p of contentParts(content)) {
    const t = textOfPart(p);
    if (t !== null) {
      const file = parseFileMarker(t);
      if (file) out.files.push({ ...file, bytes: byteLength(file.body) });
      else if (t) words.push(t);
      continue;
    }
    if (!isRecord(p)) continue;
    const meta = isRecord(p.metadata) ? p.metadata : {};
    const name = str(meta.name) ?? str(meta.filename) ?? str(p.filename) ?? str(p.name);
    const mime = str(p.mimeType) ?? str(p.mime_type) ?? '';
    const data = str(p.data) ?? str(p.base64);
    if (p.type === 'image' && data && mime.startsWith('image/')) {
      out.images.push({ name: name ?? 'image', src: `data:${mime};base64,${data}` });
      continue;
    }
    if (p.type === 'image_url') {
      const url = isRecord(p.image_url) ? str(p.image_url.url) : str(p.image_url);
      if (url?.startsWith('data:image/')) out.images.push({ name: name ?? 'image', src: url });
      else out.others.push({ name: url ?? 'image', kind: 'image link' });
      continue;
    }
    out.others.push({ name: name ?? String(p.type ?? 'block'), kind: mime === PDF_TYPE ? 'PDF' : String(p.type ?? 'block') });
  }
  out.text = words.join('\n');
  return out;
}

/**
 * The content of an edited message: the new words, then every block the original carried that was not the
 * person's words — its text files, images and PDFs (upstream dropped them on every edit).
 */
export function editedContent(content: unknown, text: string): Record<string, unknown>[] {
  const kept = contentParts(content).filter((p): p is Record<string, unknown> => {
    if (!isRecord(p)) return false;
    const t = textOfPart(p);
    return t === null || parseFileMarker(t) !== null;
  });
  return [...(text.trim() ? [{ type: 'text', text }] : []), ...kept];
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10 * 1024 ? 1 : 0)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

// --- threads -----------------------------------------------------------------------------------------------------

/** A thread in the list: its first message's words (or first file), else its id; one line, cut to `max`. */
export function threadLabel(thread: { thread_id: string; values?: unknown }, max = 72): string {
  const values = thread.values;
  const first = isRecord(values) && Array.isArray(values.messages) ? values.messages[0] : undefined;
  const parts = isRecord(first) ? splitHumanContent(first.content) : null;
  const label = (parts?.text.replace(/\s+/g, ' ').trim() || parts?.files[0]?.name || thread.thread_id).trim();
  return label.length > max ? `${label.slice(0, max - 1)}…` : label;
}

// --- tool results ------------------------------------------------------------------------------------------------

export type ToolContent = { kind: 'json'; value: Record<string, unknown> | unknown[] } | { kind: 'text'; text: string };

/** A tool's result: JSON when it is an object or a list (shown as a table), otherwise text. */
export function parseToolContent(content: unknown): ToolContent {
  const text = typeof content === 'string' ? content : messageText(content);
  const trimmed = text.trim();
  if (!trimmed.startsWith('{') && !trimmed.startsWith('[')) return { kind: 'text', text };
  try {
    const value: unknown = JSON.parse(trimmed);
    if (Array.isArray(value) || isRecord(value)) return { kind: 'json', value };
  } catch {
    // Looked like JSON and is not (a result cut at the tool cap ends mid-object): show it as the text it is.
    return { kind: 'text', text };
  }
  return { kind: 'text', text };
}

/** Upstream's preview rule: more than `chars` characters, or more than `lines` lines, is cut with an ellipsis. */
export function truncateText(text: string, { lines = 4, chars = 500 } = {}): { text: string; truncated: boolean } {
  if (text.length > chars) return { text: `${text.slice(0, chars)}…`, truncated: true };
  const rows = text.split('\n');
  if (rows.length > lines) return { text: `${rows.slice(0, lines).join('\n')}\n…`, truncated: true };
  return { text, truncated: false };
}

/** A value for a key/value cell: complex values as pretty JSON, everything else as its string. */
export const cellText = (v: unknown): string => (typeof v === 'string' ? v : v === undefined ? '' : JSON.stringify(v, null, 2) ?? String(v));
export const isComplex = (v: unknown): boolean => typeof v === 'object' && v !== null;

/** The rows a key/value table shows: an object's entries, a list's items by index, a plain value as one row. */
export function keyValueRows(value: unknown): [string, unknown][] {
  if (Array.isArray(value)) return value.map((v, i) => [String(i), v]);
  if (isRecord(value)) return Object.entries(value);
  return [['value', value]];
}

export function isHttpUrl(v: unknown): v is string {
  if (typeof v !== 'string' || !/^https?:\/\//.test(v)) return false;
  try {
    return Boolean(new URL(v).host);
  } catch {
    return false; // not a URL the browser can parse, so not a link
  }
}

// --- interrupts --------------------------------------------------------------------------------------------------

/**
 * The interrupts waiting on the person. The SDK gives one (`interrupt`, which is a list when several are pending)
 * and the list (`interrupts`); after a Stop it reports `{when: 'breakpoint'}` pseudo-interrupts, which ask nothing.
 */
export function collectInterrupts(single: unknown, list: unknown): Interrupt[] {
  const source: unknown[] = Array.isArray(list) && list.length ? list : Array.isArray(single) ? single : single ? [single] : [];
  return source.filter((i): i is Interrupt => isRecord(i) && i.when !== 'breakpoint' && i.value !== undefined);
}

export type DecisionKind = 'approve' | 'edit' | 'reject';
export interface ActionRequest {
  name: string;
  args: Record<string, unknown>;
  description?: string;
}
export interface ReviewConfig {
  actionName: string;
  allowedDecisions: DecisionKind[];
}
/** LangChain v1 HumanInTheLoopMiddleware's request, normalized to one casing. */
export interface HitlRequest {
  actionRequests: ActionRequest[];
  reviewConfigs: ReviewConfig[];
}
export type Decision =
  | { type: 'approve' }
  | { type: 'reject'; message: string }
  | { type: 'edit'; edited_action: { name: string; args: Record<string, unknown> } };

const DECISIONS: readonly DecisionKind[] = ['approve', 'edit', 'reject'];
const isDecisionKind = (v: unknown): v is DecisionKind => typeof v === 'string' && (DECISIONS as readonly string[]).includes(v);

/**
 * The interrupt value as a HITL request, or null when it is not one. The Python server sends snake_case and the
 * SDK adds camelCase aliases (ui/hitl-interrupt-payload); either is accepted.
 */
export function asHitlRequest(value: unknown): HitlRequest | null {
  if (!isRecord(value)) return null;
  const requests = value.action_requests ?? value.actionRequests;
  const configs = value.review_configs ?? value.reviewConfigs;
  if (!Array.isArray(requests) || !requests.length || !Array.isArray(configs) || !configs.length) return null;
  const actionRequests: ActionRequest[] = [];
  for (const r of requests) {
    const name = isRecord(r) ? r.name ?? r.action_name : undefined;
    if (!isRecord(r) || typeof name !== 'string' || !isRecord(r.args)) return null;
    actionRequests.push({ name, args: r.args, ...(typeof r.description === 'string' ? { description: r.description } : {}) });
  }
  const reviewConfigs: ReviewConfig[] = [];
  for (const c of configs) {
    const name = isRecord(c) ? c.action_name ?? c.actionName : undefined;
    const allowed = isRecord(c) ? c.allowed_decisions ?? c.allowedDecisions : undefined;
    if (typeof name !== 'string' || !Array.isArray(allowed)) return null;
    reviewConfigs.push({ actionName: name, allowedDecisions: allowed.filter(isDecisionKind) });
  }
  return { actionRequests, reviewConfigs };
}

/** The review config for an action: the one named for it, else the one at its position (upstream's rule). */
export function configFor(req: HitlRequest, index: number): ReviewConfig | undefined {
  const action = req.actionRequests[index];
  return req.reviewConfigs.find((c) => c.actionName === action?.name) ?? req.reviewConfigs[index];
}

/** What is selected before the person does anything: approve, else reject, else edit. */
export function defaultDecision(allowed: readonly DecisionKind[]): DecisionKind | null {
  return (['approve', 'reject', 'edit'] as const).find((k) => allowed.includes(k)) ?? null;
}

/** An argument as the text a person edits: strings as they are, everything else as JSON. */
export function argText(v: unknown): string {
  if (typeof v === 'string') return v;
  if (typeof v === 'number' || typeof v === 'boolean' || v === null) return String(v);
  return JSON.stringify(v, null, 2) ?? '';
}

export const argTexts = (args: Record<string, unknown>): Record<string, string> =>
  Object.fromEntries(Object.entries(args).map(([k, v]) => [k, argText(v)]));

/** True when any edited argument differs from the text it started as. */
export function argsChanged(args: Record<string, unknown>, edited: Record<string, string>): boolean {
  return Object.entries(args).some(([k, v]) => edited[k] !== undefined && edited[k] !== argText(v));
}

/**
 * The arguments an edit sends. An unchanged argument goes back exactly as it came. A changed one that was a
 * string stays a string; any other is parsed as JSON when it parses (a number stays a number, a list a list —
 * upstream sent every edited value as a string), else sent as the text typed.
 */
export function editedArgs(args: Record<string, unknown>, edited: Record<string, string>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(args).map(([k, original]) => {
    const text = edited[k];
    if (text === undefined || text === argText(original)) return [k, original];
    if (typeof original === 'string') return [k, text];
    try {
      return [k, JSON.parse(text) as unknown];
    } catch {
      return [k, text]; // not JSON: the text as typed
    }
  }));
}

/**
 * The decision one card sends. An edit nobody changed is an approval when approval is allowed (upstream's rule);
 * a rejection needs a reason.
 */
export function buildDecision(
  kind: DecisionKind,
  ctx: { action: ActionRequest; allowed: readonly DecisionKind[]; edited: Record<string, string>; reason: string },
): { decision: Decision } | { error: string } {
  if (!ctx.allowed.includes(kind)) return { error: `This action does not allow "${kind}".` };
  if (kind === 'approve') return { decision: { type: 'approve' } };
  if (kind === 'reject') {
    const message = ctx.reason.trim();
    return message ? { decision: { type: 'reject', message } } : { error: 'Say why it is rejected: the reason goes back to the agent.' };
  }
  if (!argsChanged(ctx.action.args, ctx.edited) && ctx.allowed.includes('approve')) return { decision: { type: 'approve' } };
  return { decision: { type: 'edit', edited_action: { name: ctx.action.name, args: editedArgs(ctx.action.args, ctx.edited) } } };
}

/**
 * The resume value for one interrupt. With several pending, LangGraph wants them answered by id; with one, the
 * value itself.
 */
export function resumeFor(all: readonly Interrupt[], active: Interrupt, value: unknown): unknown {
  return all.length > 1 && active.id ? { [active.id]: value } : value;
}

/** A typed answer to a generic interrupt: JSON when it parses, else the text. Empty is no answer. */
export function parseResumeInput(text: string): { value: unknown } | null {
  const t = text.trim();
  if (!t) return null;
  try {
    return { value: JSON.parse(t) as unknown };
  } catch {
    return { value: t }; // not JSON: the answer is the text
  }
}

/** An action or key name for a heading: `create_issue` → `Create issue`. */
export function prettify(name: string): string {
  const s = name.replace(/[_-]+/g, ' ').trim();
  return s ? s[0].toUpperCase() + s.slice(1) : name;
}

// --- markdown ------------------------------------------------------------------------------------------------------

/** True when the text has a fenced code block, so the highlighter is worth loading. */
export const hasCodeFence = (s: string): boolean => /^ {0,3}(```|~~~)/m.test(s);
/** True when the text may hold math, so KaTeX is worth loading. */
export const mayHaveMath = (s: string): boolean => /\$\$|\\\(|\\\[|\$[^\s$]/.test(s);
