import type { WritingDraft, WritingSubmission } from '../api/writing';

export interface DraftRecovery {
  body: string;
  version: number;
  uncertainVersion: number | null;
}

export interface DraftCopy extends DraftRecovery { key: string }

let documentId: string | undefined;

const legacyKey = (session: string) => `verbatrail.writing.draft.v1:${session}`;
const draftPrefix = (session: string) => `verbatrail.writing.draft.v2:${session}:`;
const intentPrefix = (session: string) => `verbatrail.writing.submit.v2:${session}:`;
const intentKey = (session: string, intent: WritingSubmission) => intentPrefix(session) + intent.idempotency_key;
const tabKey = (session: string) => `verbatrail.writing.last-draft:${session}`;

export function ownDraftKey(session: string) {
  return draftPrefix(session) + (documentId ??= crypto.randomUUID());
}

function readValue(key: string): unknown {
  const raw = localStorage.getItem(key);
  try { return raw === null ? null : JSON.parse(raw); }
  catch { return null; }
}

function asDraft(value: unknown): DraftRecovery | null {
  if (!value || typeof value !== 'object') return null;
  const draft = value as Partial<DraftRecovery>;
  if (typeof draft.body !== 'string' || !Number.isSafeInteger(draft.version) || draft.version! < 0) return null;
  const version = draft.uncertainVersion;
  if (version != null && (!Number.isSafeInteger(version) || version < 0)) return null;
  return { body: draft.body, version: draft.version!, uncertainVersion: version ?? null };
}

function asIntent(value: unknown): WritingSubmission | null {
  const draft = asDraft(value);
  const key = (value as Partial<WritingSubmission> | null)?.idempotency_key;
  return draft && typeof key === 'string' && /^[A-Za-z0-9_-]{8,100}$/.test(key)
    ? { body: draft.body, version: draft.version, idempotency_key: key } : null;
}

function legacyIntent(value: unknown) {
  return asIntent((value as { pending?: unknown } | null)?.pending);
}

function sameIntent(a: WritingSubmission | null, b: WritingSubmission) {
  return a?.idempotency_key === b.idempotency_key && a.body === b.body && a.version === b.version;
}

export function inspectWritingRecovery(session: string) {
  const drafts: DraftCopy[] = [];
  const intents = new Map<string, WritingSubmission>();
  const draftsStart = draftPrefix(session);
  const intentsStart = intentPrefix(session);
  let available = true;
  try {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith(draftsStart)) {
        const draft = asDraft(readValue(key));
        if (draft) drafts.push({ key, ...draft });
      } else if (key.startsWith(intentsStart)) {
        const intent = asIntent(readValue(key));
        if (intent && key === intentKey(session, intent)) intents.set(intent.idempotency_key, intent);
      }
    }
    const legacy = readValue(legacyKey(session));
    const pending = legacyIntent(legacy);
    if (pending) {
      if (!intents.has(pending.idempotency_key)) intents.set(pending.idempotency_key, pending);
    } else {
      const draft = asDraft(legacy);
      if (draft) drafts.push({ key: legacyKey(session), ...draft });
    }
  } catch { available = false; }
  return { drafts, intents: [...intents.values()], available };
}

export function restoreWritingDraft(session: string, server: WritingDraft, copies: DraftCopy[]) {
  let preferred: string | null = null;
  try { preferred = sessionStorage.getItem(tabKey(session)); } catch { /* All copies can still be recovered manually. */ }
  const current = copies.find(copy => copy.key === (preferred ?? ownDraftKey(session)))
    ?? (preferred === null ? copies.find(copy => copy.key === legacyKey(session)) : null);
  // Older copies stay visible for explicit recovery and cannot hide a newer server draft.
  return current?.version === server.version ? current : null;
}

export function preferServerDraft(session: string) {
  try { sessionStorage.setItem(tabKey(session), 'server'); } catch { /* Reopening still checks the draft version. */ }
}

export function readWritingDraft(key: string): DraftRecovery | null | undefined {
  try { return asDraft(readValue(key)); } catch { return undefined; }
}

export function rememberWritingDraft(session: string, draft: DraftRecovery) {
  const key = ownDraftKey(session);
  try {
    localStorage.setItem(key, JSON.stringify(draft));
    const copy = readWritingDraft(key);
    if (copy?.body !== draft.body || copy.version !== draft.version || copy.uncertainVersion !== draft.uncertainVersion) return false;
    try { sessionStorage.setItem(tabKey(session), key); } catch { /* The copy is still listed by key. */ }
    return true;
  } catch { return false; }
}

export function clearOwnWritingDraft(session: string) {
  try {
    localStorage.removeItem(ownDraftKey(session));
    return localStorage.getItem(ownDraftKey(session)) === null;
  } catch { return false; }
}

export function hasWritingIntent(session: string, intent: WritingSubmission) {
  try { return sameIntent(asIntent(readValue(intentKey(session, intent))), intent); }
  catch { return false; }
}

export function rememberWritingIntent(session: string, intent: WritingSubmission) {
  const key = intentKey(session, intent);
  try {
    const existing = localStorage.getItem(key);
    if (existing === null) localStorage.setItem(key, JSON.stringify(intent));
    return hasWritingIntent(session, intent);
  } catch { return false; }
}

export function clearWritingIntent(session: string, intent: WritingSubmission) {
  try {
    const legacy = legacyKey(session);
    if (sameIntent(legacyIntent(readValue(legacy)), intent)) {
      localStorage.removeItem(legacy);
      if (sameIntent(legacyIntent(readValue(legacy)), intent)) return false;
    }
    const key = intentKey(session, intent);
    if (!hasWritingIntent(session, intent)) return localStorage.getItem(key) === null;
    localStorage.removeItem(key);
    return localStorage.getItem(key) === null;
  } catch { return false; }
}
