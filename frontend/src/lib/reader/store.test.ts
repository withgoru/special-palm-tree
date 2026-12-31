import 'fake-indexeddb/auto';
import { IDBFactory } from 'fake-indexeddb';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
	closeExpiryNotice,
	currentAccount,
	EXPIRY_MS,
	expiryNotice,
	forgetAccount,
	getArticle,
	keptArticles,
	listArticles,
	MAX_ARTICLES,
	removeArticles,
	saveArticle,
	soon,
	sync,
	watch,
	wipe,
	type Change
} from './store.js';

const NOW = 1_000 * EXPIRY_MS;
const article = { title: 'Title', source: 'Feed', blocks: [{ kind: 'p' as const, text: 'Body' }] };
/** The stored current account, without what sync does to the others. */
async function setCurrent(account: string | undefined) {
	await forgetAccount(); // Creates the database.
	localStorage.removeItem('reader-account');
	if (account === undefined) return;
	const db = await new Promise<IDBDatabase>((resolve) => {
		const request = indexedDB.open('spt-reader');
		request.onsuccess = () => resolve(request.result);
	});
	await new Promise((resolve) => {
		const tx = db.transaction('meta', 'readwrite');
		tx.objectStore('meta').put(account, 'account');
		tx.oncomplete = resolve;
	});
	db.close();
}
/** Saves as if account were signed in, and puts the current account back. */
async function save(account: string, url: string, now = NOW) {
	const before = await currentAccount();
	await setCurrent(account);
	await saveArticle(account, url, article, now);
	await setCurrent(before);
}
const urls = async (account: string) => (await listArticles(account)).map(({ url }) => url);

beforeEach(() => {
	globalThis.indexedDB = new IDBFactory();
	const store = new Map<string, string>();
	vi.stubGlobal('localStorage', {
		getItem: (key: string) => store.get(key) ?? null,
		setItem: (key: string, value: string) => store.set(key, value),
		removeItem: (key: string) => store.delete(key)
	});
});
afterEach(() => vi.unstubAllGlobals());

describe('saveArticle and listArticles', () => {
	it('keeps one record for an account and address, the newest first', async () => {
		await save('a', 'https://one.test', NOW);
		const [first] = await listArticles('a');
		await save('a', 'https://two.test', NOW + 1);
		await save('a', 'https://one.test', NOW + 2);
		await save('b', 'https://one.test');

		const found = await listArticles('a');

		expect(found.map(({ url }) => url)).toEqual(['https://one.test', 'https://two.test']);
		expect(found[0]).toEqual({
			...article,
			account: 'a',
			url: 'https://one.test',
			id: first.id,
			saved_at: NOW + 2,
			checked_at: NOW + 2
		});
	});
});

describe('sync', () => {
	it('removes the articles of the others once another account is confirmed', async () => {
		await sync('a', NOW);
		await save('a', 'https://one.test');

		await sync('b', NOW);

		expect(await urls('a')).toEqual([]);
		expect(await currentAccount()).toBe('b');
		expect(expiryNotice()).toBe(false);
	});

	it('only hides without an answer or signed out', async () => {
		await sync('a', NOW);
		await save('a', 'https://one.test');

		await sync(undefined, NOW + EXPIRY_MS);

		expect(await urls('a')).toEqual(['https://one.test']);
		expect(await currentAccount()).toBe('a');
	});

	it('removes what was not confirmed for 30 days, and says so until closed', async () => {
		await save('a', 'https://one.test');
		await save('a', 'https://two.test');

		await sync(undefined, NOW + EXPIRY_MS + 1);

		expect(await urls('a')).toEqual([]);
		expect(expiryNotice()).toBe(true);
		closeExpiryNotice();
		expect(expiryNotice()).toBe(false);
	});

	it('counts from the latest check of the account', async () => {
		await save('a', 'https://old.test', NOW - EXPIRY_MS);
		await save('a', 'https://new.test', NOW);

		await sync(undefined, NOW + 1);

		expect(await urls('a')).toHaveLength(2);
	});

	it('writes checked_at again when the same account is confirmed, however late', async () => {
		await save('a', 'https://one.test');
		const later = NOW + 2 * EXPIRY_MS;

		await sync('a', later);

		expect((await listArticles('a'))[0]).toMatchObject({ saved_at: NOW, checked_at: later });
		expect(expiryNotice()).toBe(false);
	});
});

describe('wipe', () => {
	it('empties the database', async () => {
		await sync('a', NOW);
		await save('a', 'https://one.test');
		await save('b', 'https://one.test');

		await wipe();

		expect(await urls('a')).toEqual([]);
		expect(await urls('b')).toEqual([]);
		expect(await currentAccount()).toBeUndefined();
	});

	it('is finished at the next start when it failed', async () => {
		await save('a', 'https://one.test');
		const working = globalThis.indexedDB;
		globalThis.indexedDB = {
			open: () => {
				throw new Error('blocked');
			}
		} as unknown as IDBFactory;
		await wipe();
		globalThis.indexedDB = working;

		await sync(undefined, NOW);

		expect(await urls('a')).toEqual([]);
	});
});

describe('forgetAccount', () => {
	it('leaves no current account and keeps the articles', async () => {
		await sync('a', NOW);
		await save('a', 'https://one.test');

		await forgetAccount();

		expect(await currentAccount()).toBeUndefined();
		expect(await urls('a')).toHaveLength(1);
	});
});

describe('saveArticle', () => {
	it('keeps nothing for an account that is no longer the current one', async () => {
		await sync('a', NOW);
		await wipe();

		// An old tab, after log out.
		expect(await saveArticle('a', 'https://one.test', article)).toEqual({
			ok: false,
			error: 'signed_out'
		});
		await sync('b', NOW);
		expect((await saveArticle('a', 'https://one.test', article)).ok).toBe(false);
		expect(await urls('a')).toEqual([]);
	});

	it('refuses the one over the limit, but keeps an old one again', async () => {
		await sync('a', NOW);
		for (let n = 0; n < MAX_ARTICLES; n++) await save('a', `https://${n}.test`);

		expect(await saveArticle('a', 'https://more.test', article)).toEqual({
			ok: false,
			error: 'full'
		});
		expect((await saveArticle('a', 'https://0.test', article)).ok).toBe(true);
		expect(await urls('a')).toHaveLength(MAX_ARTICLES);
	});
});

describe('one article', () => {
	it('is found by its id for its account only, and removed alone or with all', async () => {
		await sync('a', NOW);
		await save('a', 'https://one.test');
		await save('a', 'https://two.test');
		await save('b', 'https://one.test');
		const kept = await keptArticles('a');
		const id = kept.get('https://one.test')!;

		expect([...kept.keys()].sort()).toEqual(['https://one.test', 'https://two.test']);
		expect(await getArticle('a', id)).toMatchObject({ url: 'https://one.test' });
		expect(await getArticle('b', id)).toBeUndefined();

		await removeArticles('a', 'https://one.test');
		expect(await urls('a')).toEqual(['https://two.test']);
		await removeArticles('a');
		expect(await urls('a')).toEqual([]);
		expect(await urls('b')).toHaveLength(1);
	});
});

describe('a change of account whose write fails', () => {
	it('shows nothing of the account before, also without an answer later', async () => {
		await sync('a', NOW);
		await save('a', 'https://one.test');
		const original = IDBObjectStore.prototype.put;
		// As when the disk is full: the transaction is aborted and nothing of it is kept.
		const put = vi.spyOn(IDBObjectStore.prototype, 'put').mockImplementation(function (
			this: IDBObjectStore,
			value,
			key
		) {
			const request = original.call(this, value, key);
			this.transaction.abort();
			return request;
		});

		const failed = await sync('b', NOW).then(
			() => false,
			() => true
		);
		put.mockRestore();

		expect(failed).toBe(true);
		expect(await currentAccount()).toBeUndefined();
		expect((await saveArticle('a', 'https://two.test', article)).ok).toBe(false);
	});
});

describe('watch', () => {
	it('tells other tabs of a log out', async () => {
		const changes: Change[] = [];
		const stop = watch((change) => changes.push(change));

		await wipe();
		await vi.waitFor(() => expect(changes).toContainEqual({ account: null }));
		stop();
	});
});

describe('soon', () => {
	it('gives up on what hangs or fails', async () => {
		expect(await soon(() => new Promise<string>(() => {}), 10)).toBeUndefined();
		expect(await soon(() => Promise.reject(new Error()))).toBeUndefined();
		expect(await soon(async () => 'done')).toBe('done');
	});
});
