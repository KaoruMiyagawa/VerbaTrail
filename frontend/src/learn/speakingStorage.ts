import type { SpeakingMetadata } from '../api/speaking';
import type { TutorRecord } from './speakingTutorModel';

export interface LocalRecording {
  metadata: SpeakingMetadata;
  blob: Blob;
  pending: boolean;
}

const DATABASE = 'verbatrail-speaking-v1';
const STORE = 'recordings';
const TUTOR = 'tutorials';

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE, 2);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE)) {
        request.result.createObjectStore(STORE, { keyPath: 'metadata.recording_id' });
      }
      request.result.createObjectStore(TUTOR, { keyPath: ['recordingId', 'version'] })
        .createIndex('transferExposure', ['learnerId', 'transfer.prompt.id'], { unique: true });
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
