import { describe, expect, it, vi } from 'vitest';
import {
	byDay,
	deleteSaved,
	type Item,
	listItems,
	markAllRead,
	savePost,
	alreadySaved,
	saveProblem,
	saveUrl,
	setRead,
	unsavePost,
	webUrl
} from './items';

const answer = (status: number, body: unknown) =>
	vi.fn<typeof fetch>(async () => new Response(JSON.stringify(body), { status }));

describe('item calls', () => {
	it('asks for a page', async () => {
		const fetcher = answer(200, { items: [] });

		await listItems(fetcher, 'unread');
		await listItems(fetcher, 'all', 3, '10.2');

		expect(fetcher.mock.calls.map(([path]) => path)).toEqual([
			'/api/items?filter=unread',
			'/api/items?filter=all&feed_id=3&cursor=10.2'
		]);
	});

	it('changes read states', async () => {
		const fetcher = answer(200, { status: 'ok' });

		await setRead(fetcher, 5, false);
		await markAllRead(fetcher, 'all', undefined, 100);

		expect(fetcher.mock.calls.map(([path, init]) => [path, init?.method, init?.body])).toEqual([
			['/api/items/5', 'PATCH', '{"read":false}'],
			['/api/items/read-all', 'POST', '{"filter":"all","before":100}']
		]);
	});

	it('saves, unsaves and deletes', async () => {
		const fetcher = answer(200, { id: 1, saved_id: 1, direct: false });

		await saveUrl(fetcher, 'https://example.com');
		await savePost(fetcher, 5);
		await unsavePost(fetcher, 5);
		await deleteSaved(fetcher, 6);

		expect(fetcher.mock.calls.map(([path, init]) => [path, init?.method])).toEqual([
			['/api/items', 'POST'],
			['/api/items/5/save', 'POST'],
			['/api/items/5/save', 'DELETE'],
			['/api/items/6', 'DELETE']
		]);
	});

	it('asks for no Discord message only when told so', async () => {
		const fetcher = answer(201, { id: 1 });

		await saveUrl(fetcher, 'https://example.com');
		await saveUrl(fetcher, 'https://example.com', false);

		expect(fetcher.mock.calls.map(([, init]) => JSON.parse(String(init?.body)))).toEqual([
			{ url: 'https://example.com' },
			{ url: 'https://example.com', notify: false }
		]);
	});

	it('names the item of an address that is saved already', async () => {
		const url = 'https://example.com/';
		const saved = { error: 'already_saved', id: 4, url };

		expect(alreadySaved(await saveUrl(answer(409, saved), url))).toEqual({ id: 4, url });
		expect(alreadySaved(await saveUrl(answer(409, { error: 'save_limit' }), url))).toBeUndefined();
		expect(alreadySaved(await saveUrl(answer(201, { id: 4 }), url))).toBeUndefined();
	});

	it('explains errors without their codes', () => {
		expect(saveProblem('save_limit')).toContain('500');
		expect(saveProblem('toString')).toBe(saveProblem(''));
	});

	it.each([
		[401, null, 'unauthorized'],
		[404, { error: 'not_found' }, 'not_found'],
		[200, {}, '']
	])('maps %i %j to %j', async (status, body, error) => {
		expect(await listItems(answer(status, body), 'all')).toEqual({ ok: false, error });
	});
});

describe('webUrl', () => {
	it.each(['http://example.com/a', 'HTTPS://example.com'])('links %j', (url) => {
		expect(webUrl(url)).toBe(url);
	});

	it.each(['', 'javascript:alert(1)', 'data:text/html,x', '//example.com', '/path', 'https://'])(
		'does not link %j',
		(url) => {
			expect(webUrl(url)).toBeUndefined();
		}
	);
});

describe('byDay', () => {
	it('groups by the calendar day, with a future time as today', () => {
		const now = new Date(2026, 5, 15, 0, 30).getTime();
		const item = (day: number, hour: number) =>
			({ id: day * 100 + hour, time: new Date(2026, 5, day, hour).getTime() / 1000 }) as Item;

		const groups = byDay([item(16, 9), item(15, 0), item(14, 23), item(13, 23), item(1, 0)], now);

		expect(groups.map((group) => [group.day, group.items.length])).toEqual([
			['today', 2],
			['yesterday', 1],
			['earlier', 2]
		]);
	});
});
