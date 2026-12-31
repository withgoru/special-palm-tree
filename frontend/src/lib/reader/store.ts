/**
 * The articles kept on this device (design.md 4, "Reader"). Each belongs to the account value of
 * GET /api/me; only that account's are ever handed out.
 */

import type { Block } from './extract.js';

export const DATABASE = 'spt-reader';
/** An account that could not be confirmed for this long loses its articles. */
export const EXPIRY_MS = 30 * 24 * 60 * 60 * 1000;
/** How many articles one account may keep. Nothing is removed to make room. */
export const MAX_ARTICLES = 200;
/** localStorage: the account the server named last, also when IndexedDB took no write. */
const CURRENT = 'reader-account';
/** BroadcastChannel: what other tabs must know. */
const CHANNEL = 'spt-reader';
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
	/** The end was left out (extract.ts). */
	truncated?: boolean;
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

/**
 * account: the one whose articles may be shown now, null for nobody's. Without it, only the
 * articles kept have changed.
 */
export interface Change {
	account?: string | null;
}

function tell(change: Change) {
	try {
		const channel = new BroadcastChannel(CHANNEL);
		channel.postMessage(change);
		channel.close();
	} catch {
		// Not supported: other tabs learn of it at their next change of screen.
	}
}

/** Calls listener for every Change, of this tab or another, until the result is called. */
export function watch(listener: (change: Change) => void) {
	try {
		const channel = new BroadcastChannel(CHANNEL);
		channel.onmessage = (event) => listener(event.data as Change);
		return () => channel.close();
	} catch {
		return () => {};
	}
}

/** The CURRENT mark, or null. */
function marked() {
	try {
		return localStorage.getItem(CURRENT);
	} catch {
		return null;
	}
}

function mark(account: string) {
	try {
		localStorage.setItem(CURRENT, account);
	} catch {
		// Storage is blocked or full.
	}
}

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
	// Before the work: other tabs hide the articles even if it fails.
	tell({ account: null });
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
	// Before the write, which may fail: the account before this one must not be shown again.
	if (confirmed && confirmed !== marked()) {
		mark(confirmed);
		tell({ account: confirmed });
	}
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
	if (expired) {
		flag.set(EXPIRED, true);
		tell({});
	}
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

/** The stored account, unless the mark says that the server has named another since. */
function accountIn(tx: IDBTransaction) {
	const request = tx.objectStore(META).get('account');
	return () => {
		const account = request.result as string | undefined;
		const last = marked();
		return last === null || last === account ? account : undefined;
	};
}

/** The account the server named last, for when it gives no answer. */
export function currentAccount() {
	return transaction('readonly', accountIn);
}

/** Someone signed in and the server has not yet said who: show nobody's articles. */
export async function forgetAccount() {
	tell({ account: null });
	await transaction('readwrite', (tx) => {
		tx.objectStore(META).delete('account');
		return () => {};
	});
}

export type Saved = { ok: true; id: string } | { ok: false; error: 'full' | 'signed_out' };

/**
 * Keeps the article, if account is still the current one: another tab may have signed out since
 * this one asked for the page.
 */
export async function saveArticle(
	account: string,
	url: string,
	article: Article,
	now = Date.now()
) {
	const saved = await transaction<Saved>('readwrite', (tx) => {
		const articles = tx.objectStore(ARTICLES);
		let result: Saved = { ok: false, error: 'signed_out' };
		const current = accountIn(tx);
		const found = articles.get([account, url]);
		const count = articles.count(ofAccount(account));
		// The last request: the others have their results by now.
		count.onsuccess = () => {
			if (flag.get(WIPE) || current() !== account) return;
			const old = found.result as Stored | undefined;
			if (!old && count.result >= MAX_ARTICLES) {
				result = { ok: false, error: 'full' };
				return;
			}
			const id = old?.id ?? crypto.randomUUID();
			const { title, source, blocks, truncated } = article;
			const value = { account, url, id, title, source, blocks, truncated };
			articles.put({ ...value, saved_at: now, checked_at: now } satisfies Stored);
			result = { ok: true, id };
		};
		return () => result;
	});
	if (saved.ok) tell({});
	return saved;
}

/** The address and id of each of the account's articles, without reading any of them. */
export function keptArticles(account: string) {
	return transaction('readonly', (tx) => {
		const kept = new Map<string, string>();
		const cursor = tx.objectStore(ARTICLES).index('id').openKeyCursor();
		cursor.onsuccess = () => {
			if (!cursor.result) return;
			const [owner, url] = cursor.result.primaryKey as [string, string];
			if (owner === account) kept.set(url, cursor.result.key as string);
			cursor.result.continue();
		};
		return () => kept;
	});
}

export function getArticle(account: string, id: string) {
	return transaction('readonly', (tx) => {
		const request = tx.objectStore(ARTICLES).index('id').get(id);
		return () => {
			const article = request.result as Stored | undefined;
			return article?.account === account ? article : undefined;
		};
	});
}

/** One article of the account, or all of them without a url. */
export async function removeArticles(account: string, url?: string) {
	await transaction('readwrite', (tx) => {
		tx.objectStore(ARTICLES).delete(url === undefined ? ofAccount(account) : [account, url]);
		return () => {};
	});
	tell({});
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
