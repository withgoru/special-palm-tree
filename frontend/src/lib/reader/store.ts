/**
 * The articles kept on this device (design.md 4, "Reader"). Each belongs to the account value of
 * GET /api/me; only that account's are ever handed out.
 */

import type { Block } from './extract.js';

export const DATABASE = 'spt-reader';
/** An account that could not be confirmed for this long loses its articles. */
export const EXPIRY_MS = 30 * 24 * 60 * 60 * 1000;
// checked_at is written again only after this long: a write copies the whole article.
const REFRESH_MS = 60 * 60 * 1000;

const ARTICLES = 'articles';
const META = 'meta';
/** Key [account, checked_at]: what expiry needs, without reading any article. */
const CHECKED = 'checked';
/** localStorage: a removal that has not finished, and a notice the user has not closed. */
const WIPE = 'reader-wipe';
const EXPIRED = 'reader-expired';

export interface Article {
	title: string;
	/** The name of the feed, or ''. */
	source: string;
	blocks: Block[];
}

export interface Stored extends Article {
	account: string;
	url: string;
	/** For addresses of the screen, so that they never carry the article's own. */
	id: string;
	saved_at: number;
	checked_at: number;
}

const flag = {
	get(key: string) {
		try {
			return localStorage.getItem(key) !== null;
		} catch {
			return false;
		}
	},
	set(key: string, on: boolean) {
		try {
			if (on) localStorage.setItem(key, '1');
			else localStorage.removeItem(key);
		} catch {
			// Storage is blocked.
		}
	}
};

function open() {
	return new Promise<IDBDatabase>((resolve, reject) => {
		const request = indexedDB.open(DATABASE, 1);
		request.onupgradeneeded = () => {
			const articles = request.result.createObjectStore(ARTICLES, {
				keyPath: ['account', 'url']
			});
			articles.createIndex(CHECKED, ['account', 'checked_at']);
			articles.createIndex('id', 'id', { unique: true });
			request.result.createObjectStore(META);
		};
		request.onsuccess = () => resolve(request.result);
		request.onerror = () => reject(request.error);
	});
}

/** One transaction over both stores. It resolves once the work is on the disk. */
async function transaction<T>(mode: IDBTransactionMode, work: (tx: IDBTransaction) => () => T) {
	const db = await open();
	try {
		return await new Promise<T>((resolve, reject) => {
			const tx = db.transaction([ARTICLES, META], mode);
			tx.oncomplete = () => resolve(result());
			tx.onabort = () => reject(tx.error);
			const result = work(tx);
		});
	} finally {
		db.close();
	}
}

const ofAccount = (account: string) => IDBKeyRange.bound([account], [account, []]);

/** Removes every article of every account: log out and account deletion. */
export async function wipe() {
	// Kept until it worked, so that a closed tab or an error leaves it to the next start.
	flag.set(WIPE, true);
	flag.set(EXPIRED, false);
	try {
		await transaction('readwrite', (tx) => {
			tx.objectStore(ARTICLES).clear();
			tx.objectStore(META).clear();
			return () => {};
		});
		flag.set(WIPE, false);
	} catch {
		// sync tries again.
	}
}

/**
 * Run at every start of the app and change of screen. confirmed is the account the server has just
 * named: the others lose their articles. Without it (signed out, or no answer) nothing is removed
 * but what expired.
 */
export async function sync(confirmed: string | undefined, now = Date.now()) {
	if (flag.get(WIPE)) await wipe();
	const expired = await transaction('readwrite', (tx) => {
		const articles = tx.objectStore(ARTICLES);
		const latest = new Map<string, number>();
		let removed = false;
		if (confirmed) tx.objectStore(META).put(confirmed, 'account');
		const keys = articles.index(CHECKED).openKeyCursor();
		keys.onsuccess = () => {
			const cursor = keys.result;
			if (cursor) {
				const [account, checked] = cursor.key as [string, number];
				if (confirmed && account !== confirmed) articles.delete(cursor.primaryKey);
				else latest.set(account, Math.max(checked, latest.get(account) ?? 0));
				cursor.continue();
				return;
			}
			for (const [account, checked] of latest) {
				// The confirmed account was checked now, however long ago the last time was.
				if (account === confirmed) {
					refresh(articles, account, now);
				} else if (now - checked > EXPIRY_MS) {
					removed = true;
					const old = articles.index(CHECKED).openKeyCursor(ofAccount(account));
					old.onsuccess = () => {
						if (!old.result) return;
						articles.delete(old.result.primaryKey);
						old.result.continue();
					};
				}
			}
		};
		return () => removed;
	});
	if (expired) flag.set(EXPIRED, true);
}

function refresh(articles: IDBObjectStore, account: string, now: number) {
	const stale = IDBKeyRange.bound([account], [account, now - REFRESH_MS]);
	const found = articles.index(CHECKED).openCursor(stale);
	// Collected first: a changed checked_at moves the entry within the index being walked.
	const old: Stored[] = [];
	found.onsuccess = () => {
		const cursor = found.result;
		if (cursor) {
			old.push(cursor.value as Stored);
			cursor.continue();
			return;
		}
		for (const article of old) articles.put({ ...article, checked_at: now });
	};
}

/** The account the server named last, for when it gives no answer. */
export function currentAccount() {
	return transaction('readonly', (tx) => {
		const request = tx.objectStore(META).get('account');
		return () => request.result as string | undefined;
	});
}

/** Someone signed in and the server has not yet said who: show nobody's articles. */
export function forgetAccount() {
	return transaction('readwrite', (tx) => {
		tx.objectStore(META).delete('account');
		return () => {};
	});
}

export function saveArticle(account: string, url: string, article: Article, now = Date.now()) {
	return transaction('readwrite', (tx) => {
		const articles = tx.objectStore(ARTICLES);
		const found = articles.get([account, url]);
		found.onsuccess = () => {
			const id = (found.result as Stored | undefined)?.id ?? crypto.randomUUID();
			const { title, source, blocks } = article;
			const value = { account, url, id, title, source, blocks, saved_at: now, checked_at: now };
			articles.put(value satisfies Stored);
		};
		return () => {};
	});
}

/** The account's articles, the newest first. */
export function listArticles(account: string) {
	return transaction('readonly', (tx) => {
		const request = tx.objectStore(ARTICLES).index(CHECKED).getAll(ofAccount(account));
		return () => (request.result as Stored[]).sort((a, b) => b.saved_at - a.saved_at);
	});
}

/** Whether articles expired and the user has not closed the notice yet. */
export const expiryNotice = () => flag.get(EXPIRED);
export const closeExpiryNotice = () => flag.set(EXPIRED, false);

/**
 * work, or undefined when it fails or takes long: IndexedDB can be blocked, and the app must not
 * wait on it. The work itself goes on.
 */
export async function soon<T>(work: () => Promise<T>, limit = 400) {
	let timer;
	try {
		return await Promise.race([
			work(),
			new Promise<undefined>((resolve) => (timer = setTimeout(resolve, limit)))
		]);
	} catch {
		return undefined;
	} finally {
		clearTimeout(timer);
	}
}
