import 'fake-indexeddb/auto';
import { IDBFactory } from 'fake-indexeddb';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
	closeExpiryNotice,
	currentAccount,
	EXPIRY_MS,
	expiryNotice,
	forgetAccount,
	listArticles,
	saveArticle,
	soon,
	sync,
	wipe
} from './store.js';

const NOW = 1_000 * EXPIRY_MS;
const article = { title: 'Title', source: 'Feed', blocks: [{ kind: 'p' as const, text: 'Body' }] };
const save = (account: string, url: string, now = NOW) => saveArticle(account, url, article, now);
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

describe('soon', () => {
	it('gives up on what hangs or fails', async () => {
		expect(await soon(() => new Promise<string>(() => {}), 10)).toBeUndefined();
		expect(await soon(() => Promise.reject(new Error()))).toBeUndefined();
		expect(await soon(async () => 'done')).toBe('done');
	});
});
