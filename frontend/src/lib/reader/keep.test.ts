// @vitest-environment jsdom
import 'fake-indexeddb/auto';
import { IDBFactory } from 'fake-indexeddb';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { keep, keepProblem } from './keep.js';
import { listArticles, sync } from './store.js';

const post = { id: 7, url: 'https://one.test/a', title: 'In the list', source: 'Feed' };
const words = 'Words of the article that is long enough to be read. '.repeat(20);
const html = `<html><head><title>Page</title></head><body><article><p>${words}</p></article></body></html>`;

const answer = (body: string, status = 200) =>
	vi.fn<typeof fetch>(async () => new Response(body, { status }));

beforeEach(async () => {
	globalThis.indexedDB = new IDBFactory();
	localStorage.clear();
	await sync('a');
});

describe('keep', () => {
	it('keeps the text of the page under the title of the list', async () => {
		const fetcher = answer(html);

		expect(await keep(fetcher, 'a', post)).toMatchObject({ ok: true });

		expect(fetcher).toHaveBeenCalledWith('/api/items/7/page', { method: 'POST' });
		const [article] = await listArticles('a');
		expect(article).toMatchObject({ url: post.url, title: post.title, source: 'Feed' });
		expect(article.blocks).toEqual([{ kind: 'p', text: words.trim() }]);
	});

	it('keeps nothing when the site refuses, and says so without the code', async () => {
		const result = await keep(answer('{"error":"http_403"}', 422), 'a', post);

		expect(result).toEqual({ ok: false, error: 'http_403' });
		expect(await listArticles('a')).toEqual([]);
		expect(keepProblem('http_403')).toBe(
			'This site does not allow keeping it. Please read the original.'
		);
		expect(keepProblem('http_500')).not.toContain('500');
		expect(keepProblem('http_500')).not.toBe(keepProblem('http_403'));
	});

	it('keeps nothing for an account that signed out meanwhile', async () => {
		expect(await keep(answer(html), 'b', post)).toEqual({ ok: false, error: 'signed_out' });
	});
});
