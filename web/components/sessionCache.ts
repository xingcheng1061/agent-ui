/**
 * Browser-side cache of in-flight conversation state, so a reload can pick up
 * a running turn. Transcripts are deliberately NOT cached: every session
 * switch and every reload reads the server's jsonl, which stays the single
 * source of truth for history.
 */
import type { SessionStream } from './sessionStore';

const DB_NAME = 'agent-ui-session-cache';
const DB_VERSION = 2;
const STORE_STREAMS = 'streams';
/** Keep the most recently touched conversations; older ones are dropped. */
const CACHE_LIMIT = 40;

interface CachedStream extends SessionStream {
	readonly sessionId: string;
}

let database: Promise<IDBDatabase> | undefined;

function open(): Promise<IDBDatabase> {
	database ??= new Promise((resolve, reject) => {
		const request = indexedDB.open(DB_NAME, DB_VERSION);
		request.onupgradeneeded = () => {
			const db = request.result;
			// Version 1 also held a transcripts store; it is no longer used.
			if (db.objectStoreNames.contains('transcripts')) {
				db.deleteObjectStore('transcripts');
			}
			if (!db.objectStoreNames.contains(STORE_STREAMS)) {
				db.createObjectStore(STORE_STREAMS, { keyPath: 'sessionId' });
			}
		};
		request.onsuccess = () => resolve(request.result);
		request.onerror = () => reject(request.error);
	});
	return database;
}

function request<T>(operation: IDBRequest<T>): Promise<T> {
	return new Promise((resolve, reject) => {
		operation.onsuccess = () => resolve(operation.result);
		operation.onerror = () => reject(operation.error);
	});
}

async function withStore<T>(name: string, mode: IDBTransactionMode, run: (store: IDBObjectStore) => Promise<T>): Promise<T> {
	const db = await open();
	return new Promise((resolve, reject) => {
		const tx = db.transaction(name, mode);
		const store = tx.objectStore(name);
		let result: T;
		tx.oncomplete = () => resolve(result);
		tx.onerror = () => reject(tx.error);
		void run(store).then(value => { result = value; }).catch(reject);
	});
}

/** Reads a cached stream slot; merged into the in-memory map on startup. */
export async function readCachedStreams(): Promise<readonly CachedStream[]> {
	try {
		return await withStore(STORE_STREAMS, 'readonly', store =>
			request(store.getAll() as IDBRequest<CachedStream[]>));
	} catch {
		return [];
	}
}

/** Persists one stream slot. Fired and forgotten from the write path. */
export function writeCachedStream(sessionId: string, stream: SessionStream): void {
	void withStore(STORE_STREAMS, 'readwrite', async store => {
		store.put({ ...stream, sessionId } satisfies CachedStream);
		const all = await request(store.getAll() as IDBRequest<CachedStream[]>);
		if (all.length > CACHE_LIMIT) {
			all.sort((a, b) => a.updatedAt - b.updatedAt);
			for (const old of all.slice(0, all.length - CACHE_LIMIT)) {
				store.delete(old.sessionId);
			}
		}
	}).catch(() => undefined);
}
