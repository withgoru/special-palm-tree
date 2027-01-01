import { afterEach, describe, expect, it, vi } from 'vitest';
import { Adder } from '#lib/adding.svelte.js';

const answer = (status: number, body: object) => new Response(JSON.stringify(body), { status });
const sent: { url: string; init: RequestInit; reply: (response: Response) => void }[] = [];

function stub() {
	sent.length = 0;
	vi.stubGlobal('fetch', (_path: string, init: RequestInit) => {
		const { url } = JSON.parse(init.body as string) as { url: string };
		return new Promise<Response>((reply) => sent.push({ url, init, reply }));
	});
}
const asked = () => sent.map((request) => request.url);
const settle = () => new Promise((resolve) => setTimeout(resolve));

afterEach(() => vi.unstubAllGlobals());

describe('Adder', () => {
	it('lists and sends at once, and keeps what failed', async () => {
		stub();
		const adder = new Adder();

		expect(adder.add('https://a.example', true)).toBe(true);
		expect(adder.add('https://b.example', false)).toBe(true);
		expect(adder.add('https://a.example', true)).toBe(false);

		expect(adder.rows.map((row) => row.url)).toEqual(['https://b.example', 'https://a.example']);
		expect(asked()).toEqual(['https://a.example', 'https://b.example']);
		// Delivered even if the tab is closed right after.
		expect(sent.every((request) => request.init.keepalive)).toBe(true);

		sent[0].reply(answer(429, { error: 'rate_limited' }));
		sent[1].reply(answer(201, { id: 2 }));
		await settle();

		expect(adder.rows).toMatchObject([{ url: 'https://a.example', error: 'rate_limited' }]);
		adder.retry(adder.rows[0].key);
		sent[2].reply(answer(201, { id: 1 }));
		await settle();
		expect(adder.rows).toEqual([]);
	});

	it('keeps a row while a screen takes its answer, and tells no screen that left', async () => {
		stub();
		const adder = new Adder();
		let shown = () => {};
		const listener = vi.fn(() => new Promise<void>((resolve) => (shown = resolve)));
		const leave = adder.listen(listener);

		adder.add('https://a.example', true);
		sent[0].reply(answer(201, { id: 1 }));
		await settle();
		expect(adder.rows).toHaveLength(1);
		shown();
		await settle();
		expect(adder.rows).toEqual([]);

		leave();
		adder.add('https://b.example', true);
		sent[1].reply(answer(400, { error: 'blocked_url' }));
		await settle();
		expect(listener).toHaveBeenCalledTimes(1);
		expect(adder.rows).toMatchObject([{ error: 'blocked_url' }]);
	});

	it('drops the rows and late answers of another account or of nobody', async () => {
		stub();
		const adder = new Adder();
		const listener = vi.fn(async () => {});
		adder.listen(listener);
		adder.of('a');
		adder.add('https://a.example', true);

		adder.of(undefined);
		adder.of('a');
		adder.changed({});
		adder.changed({ account: 'a' });
		expect(adder.rows).toHaveLength(1);

		adder.changed({ account: null });
		expect(adder.rows).toEqual([]);
		sent[0].reply(answer(201, { id: 1 }));
		await settle();
		expect(listener).not.toHaveBeenCalled();

		adder.of('a');
		adder.add('https://a.example', true);
		adder.of('b');
		expect(adder.rows).toEqual([]);
	});
});
