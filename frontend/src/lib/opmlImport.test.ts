import { describe, expect, it } from 'vitest';
import type { Feed } from './feeds';
import { type Addition, type Removal, runImport } from './opmlImport';

const url = (name: string) => `https://${name}.example.com/`;
const feed = (id: number, name: string): Feed => ({
	id,
	url: url(name),
	title: name,
	status: 'ok',
	last_error: null,
	last_success_at: null,
	notify: true
});

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

/**
 * A stand-in for /api/feeds with room for two. fail: per request ("POST a", "DELETE 1", "GET"), an
 * error code, 'lost' (done, no answer) or 'dropped' (not done, no answer), used in turn.
 */
function server(names: string[], fail: Record<string, (string | undefined)[]> = {}) {
	let feeds = names.map((name, i) => feed(i + 1, name));
	let id = feeds.length;
	const calls: string[] = [];
	const fetcher = (async (path: string, init?: RequestInit) => {
		const method = init?.method ?? 'GET';
		const name = init?.body
			? new URL(JSON.parse(init.body as string).url).hostname.split('.')[0]
			: path.split('/')[3];
		const key = name ? `${method} ${name}` : method;
		if (key !== 'GET') calls.push(key);
		const failure = fail[key]?.shift();
		if (failure === 'dropped') throw new TypeError('offline');
		if (failure && failure !== 'lost') {
			return json(failure === 'unauthorized' ? 401 : 409, { error: failure });
		}
		let response = json(200, { feeds });
		if (method === 'DELETE') {
			feeds = feeds.filter((one) => one.id !== Number(name));
			response = json(200, { status: 'ok' });
		} else if (method === 'POST') {
			if (feeds.length >= 2) return json(409, { error: 'feed_limit_user' });
			const added = feed(++id, name);
			feeds = [...feeds, added];
			response = json(201, added);
		}
		if (failure === 'lost') throw new TypeError('lost');
		return response;
	}) as typeof fetch;
	return { fetcher, calls, names: () => feeds.map((one) => one.title) };
}

async function run(
	api: ReturnType<typeof server>,
	add: string[],
	remove: number[],
	stopped: () => boolean = () => false
) {
	const additions: Addition[] = add.map((name) => ({
		entry: { url: url(name), title: name },
		state: 'waiting'
	}));
	const removals: Removal[] = remove.map((id) => ({
		feed: feed(id, ['x', 'y'][id - 1]),
		state: 'waiting'
	}));
	const stop = await runImport({
		fetcher: api.fetcher,
		limit: 2,
		additions,
		removals,
		stopped
	});
	return {
		stop,
		additions: additions.map((one) => one.state),
		removals: removals.map((one) => one.state)
	};
}

describe('runImport', () => {
	it('fills free room first, then removes one and adds one', async () => {
		const api = server(['x']);

		const result = await run(api, ['a', 'b'], [1]);

		expect(api.calls).toEqual(['POST a', 'DELETE 1', 'POST b']);
		expect(result).toEqual({
			stop: undefined,
			additions: ['added', 'added'],
			removals: ['removed']
		});
	});

	it('gives the place of a failed addition to the next, removing no more', async () => {
		const api = server(['x', 'y'], { 'POST a': ['timeout'] });

		const result = await run(api, ['a', 'b'], [1]);

		expect(api.calls).toEqual(['DELETE 1', 'POST a', 'POST b']);
		expect(result.additions).toEqual(['failed', 'added']);
		expect(api.names()).toEqual(['y', 'b']);
	});

	it.each(['rate_limited', 'feed_limit_total', 'feed_limit_user', 'unauthorized'])(
		'stops on %s and keeps the other subscriptions',
		async (code) => {
			const api = server(['x', 'y'], { 'POST a': [code] });

			const result = await run(api, ['a', 'b'], [1, 2]);

			expect(api.calls).toEqual(['DELETE 1', 'POST a']);
			expect(result).toEqual({
				stop: code,
				additions: ['failed', 'untried'],
				removals: ['removed', 'kept']
			});
			expect(api.names()).toEqual(['y']);
		}
	);

	it('adds nothing for a removal that fails', async () => {
		const api = server(['x', 'y'], { 'DELETE 1': ['failed'] });

		const result = await run(api, ['a'], [1]);

		expect(api.calls).toEqual(['DELETE 1']);
		expect(result).toEqual({ stop: 'full', additions: ['untried'], removals: ['failed'] });
	});

	it('reads the list again when an answer is lost, and goes on', async () => {
		const api = server(['x', 'y'], { 'DELETE 1': ['lost'], 'POST a': ['lost'] });

		const result = await run(api, ['a', 'b'], [1, 2]);

		expect(api.calls).toEqual(['DELETE 1', 'POST a', 'DELETE 2', 'POST b']);
		expect(result.additions).toEqual(['added', 'added']);
		expect(result.removals).toEqual(['removed', 'removed']);
	});

	it('takes an unanswered request that changed nothing as failed', async () => {
		const api = server(['x', 'y'], { 'DELETE 1': ['dropped'], 'POST a': ['dropped'] });

		const result = await run(api, ['a', 'b'], [1, 2]);

		expect(api.calls).toEqual(['DELETE 1', 'DELETE 2', 'POST a', 'POST b']);
		expect(result.removals).toEqual(['failed', 'removed']);
		expect(result.additions).toEqual(['failed', 'added']);
	});

	it.each([
		['DELETE 1', ['DELETE 1'], ['untried', 'untried'], ['unknown', 'kept']],
		['POST a', ['DELETE 1', 'POST a'], ['unknown', 'untried'], ['removed', 'kept']]
	])('stops when the connection is gone at %s', async (at, calls, additions, removals) => {
		const api = server(['x', 'y'], { [at]: ['dropped'], GET: [undefined, 'dropped'] });

		const result = await run(api, ['a', 'b'], [1, 2]);

		expect(api.calls).toEqual(calls);
		expect(result).toEqual({ stop: 'offline', additions, removals });
	});

	it('does nothing if the list cannot be read at the start', async () => {
		const api = server(['x', 'y'], { GET: ['dropped'] });

		const result = await run(api, ['a'], [1]);

		expect(api.calls).toEqual([]);
		expect(result).toEqual({ stop: 'offline', additions: ['untried'], removals: ['kept'] });
	});

	it('removes nothing for a feed that is already subscribed, or when room appeared', async () => {
		const api = server(['x', 'a']);

		expect(await run(api, ['a'], [1])).toMatchObject({
			additions: ['already'],
			removals: ['kept']
		});
		expect(await run(server(['x']), ['b'], [1])).toMatchObject({ removals: ['kept'] });
		expect(api.calls).toEqual([]);
	});

	it('finishes the pair it is in when stopped, and starts no other', async () => {
		const api = server(['x', 'y']);

		const result = await run(api, ['a', 'b'], [1, 2], () => api.calls.length > 0);

		expect(api.calls).toEqual(['DELETE 1', 'POST a']);
		expect(result).toEqual({
			stop: 'stopped',
			additions: ['added', 'untried'],
			removals: ['removed', 'kept']
		});
	});
});
