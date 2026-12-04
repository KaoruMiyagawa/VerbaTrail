import type { SpeakingMetadata, SpeakingPrompt } from '../api/speaking';
import { SPEAKING_TUTOR_VERSION, type TrainingTake, type TutorRecord } from './speakingTutorModel';
import { promptKey, recordingPromptKey, type SpeakingRun } from './speakingPractice';

export interface LocalRecording {
  metadata: SpeakingMetadata;
  blob: Blob;
  pending: boolean;
}

const DATABASE = 'verbatrail-speaking-v1';
const STORE = 'recordings';
const TUTOR = 'tutorials';
const RUNS = 'practice-runs';
const REVIEWS = 'review-recordings';

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, 4);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE)) {
        request.result.createObjectStore(STORE, { keyPath: 'metadata.recording_id' });
      }
      if (!request.result.objectStoreNames.contains(TUTOR)) {
        request.result.createObjectStore(TUTOR, { keyPath: ['recordingId', 'version'] })
          .createIndex('transferExposure', ['learnerId', 'transfer.prompt.id'], { unique: true });
      }
      if (!request.result.objectStoreNames.contains(RUNS)) {
        request.result.createObjectStore(RUNS, { keyPath: 'id' }).createIndex('learner', 'learnerId');
      }
      if (!request.result.objectStoreNames.contains(REVIEWS)) {
        request.result.createObjectStore(REVIEWS, { keyPath: ['learnerId', 'reviewId'] });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
    request.onblocked = () => reject(new Error('IndexedDB is blocked'));
  });
}

async function transaction<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest<T>, storeName = STORE): Promise<T> {
  const db = await openDatabase();
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction(storeName, mode);
      const request = operation(tx.objectStore(storeName));
      tx.oncomplete = () => resolve(request.result);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error ?? new Error('IndexedDB transaction aborted'));
    });
  } finally {
    db.close();
  }
}

export const listRecordings = async (learner: string) =>
  (await transaction<LocalRecording[]>('readonly', store => store.getAll()))
    .filter(item => item.metadata.learner_id === learner);
export const saveRecording = (item: LocalRecording) =>
  transaction<IDBValidKey>('readwrite', store => store.put(item));

export const listSpeakingRuns = (learner: string) =>
  transaction<SpeakingRun[]>('readonly', store => store.index('learner').getAll(learner), RUNS);

export async function saveSpeakingRun(run: SpeakingRun, recording?: LocalRecording) {
  const db = await openDatabase();
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(recording ? [RUNS, STORE] : RUNS, 'readwrite');
      const runs = tx.objectStore(RUNS);
      const lookup = runs.get(run.id);
      lookup.onsuccess = () => {
        const current = lookup.result as SpeakingRun | undefined;
        if ((current?.revision ?? 0) !== run.revision - 1 || (current && run.learnerId !== current.learnerId)) {
          tx.abort();
          return;
        }
        if (recording) {
          const step = run.steps[run.cursor];
          const metadata = recording.metadata;
          if (!current || current.cursor !== run.cursor || current.steps[run.cursor].recordingId ||
              step.recordingId !== metadata.recording_id || metadata.learner_id !== run.learnerId ||
              promptKey(step.prompt) !== recordingPromptKey(metadata)) {
            tx.abort();
            return;
          }
          tx.objectStore(STORE).add(recording);
        }
        runs.put(run);
      };
      tx.oncomplete = () => resolve();
      tx.onabort = () => reject(tx.error ?? new Error('Speaking practice changed in another window'));
      tx.onerror = () => reject(tx.error);
    });
  } finally { db.close(); }
}
export async function deleteRecording(id: string) {
  const db = await openDatabase();
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction([STORE, TUTOR], 'readwrite');
      tx.objectStore(STORE).delete(id);
      tx.objectStore(TUTOR).delete(IDBKeyRange.bound([id], [id, []]));
      tx.oncomplete = () => resolve();
      tx.onabort = () => reject(tx.error ?? new Error('IndexedDB transaction aborted'));
      tx.onerror = () => reject(tx.error);
    });
  } finally { db.close(); }
}

export const listSpeakingTutorials = async (learner: string) =>
  (await transaction<TutorRecord[]>('readonly', store => store.getAll(), TUTOR))
    .filter(item => item.learnerId === learner);

export async function openSpeakingTutorial(item: LocalRecording, prompt?: SpeakingPrompt) {
  const metadata = item.metadata;
  const entries = await listSpeakingTutorials(metadata.learner_id);
  const existing = entries.find(entry => entry.recordingId === metadata.recording_id &&
    entry.version === SPEAKING_TUTOR_VERSION && entry.promptVersion === metadata.prompt_version);
  if (existing) return existing;
  if (!prompt || promptKey(prompt) !== recordingPromptKey(metadata)) throw new Error('口语题目版本当前不可用。');
  const record: TutorRecord = {
    recordingId: metadata.recording_id, learnerId: metadata.learner_id, version: SPEAKING_TUTOR_VERSION, revision: 1,
    promptVersion: prompt.version, prompt: {
      id: prompt.id, text: prompt.text, kind: prompt.kind, part: prompt.part, topic: prompt.topic,
      cues: prompt.cue_points, discussionFocus: prompt.discussion_focus,
    },
    initial: {},
  };
  await saveSpeakingTutorial(record);
  return record;
}

type ReviewRecording = { learnerId: string; reviewId: string; take: TrainingTake };
export const getReviewRecording = (learnerId: string, reviewId: string) =>
  transaction<ReviewRecording | undefined>('readonly', store => store.get([learnerId, reviewId]), REVIEWS);
export const saveReviewRecording = (record: ReviewRecording) =>
  transaction<IDBValidKey>('readwrite', store => store.put(record), REVIEWS);
export async function saveSpeakingTutorial(record: TutorRecord) {
  const db = await openDatabase();
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction([STORE, TUTOR], 'readwrite');
      const ownership = tx.objectStore(STORE).get(record.recordingId);
      const tutorials = tx.objectStore(TUTOR);
      const snapshot = tutorials.get([record.recordingId, record.version]);
      snapshot.onsuccess = () => {
        const recording = ownership.result as LocalRecording | undefined;
        const current = snapshot.result as TutorRecord | undefined;
        if (recording?.metadata.learner_id !== record.learnerId ||
            (current?.revision ?? 0) !== record.revision - 1) {
          tx.abort();
          return;
        }
        tutorials.put(record);
      };
      tx.oncomplete = () => resolve();
      tx.onabort = () => reject(tx.error ?? new Error('Speaking tutorial changed in another window'));
      tx.onerror = () => reject(tx.error);
    });
  } finally { db.close(); }
}
