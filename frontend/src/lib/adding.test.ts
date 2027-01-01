import { afterEach, describe, expect, it, vi } from 'vitest';
import { Adder, type Saved } from '#lib/adding.svelte.js';

const answer = (status: number, body: object) => new Response(JSON.stringify(body), { status });
const sent: { url: string; reply: (response: Response) => void }[] = [];

function stub() {
	sent.length = 0;
	vi.stubGlobal('fetch', (_path: string, init: RequestInit) => {
		const { url } = JSON.parse(init.body as string) as { url: string };
		return new Promise<Response>((reply) => sent.push({ url, reply }));
	});
}
const asked = () => sent.map((request) => request.url);
const settle = () => new Promise((resolve) => setTimeout(resolve));
const answered = async (result: Saved) => (result.ok ? undefined : result.error);

afterEach(() => vi.unstubAllGlobals());

describe('Adder', () => {
	it('lists and sends at once, and keeps what failed', async () => {
		stub();
		const adder = new Adder(true, answered);

		expect(adder.add('https://a.example')).toBe(true);
		expect(adder.add('https://b.example')).toBe(true);
		expect(adder.add('https://a.example')).toBe(false);

		expect(adder.rows.map((row) => row.url)).toEqual(['https://b.example', 'https://a.example']);
		expect(asked()).toEqual(['https://a.example', 'https://b.example']);

		sent[0].reply(answer(429, { error: 'rate_limited' }));
		sent[1].reply(answer(201, { id: 2 }));
		await settle();

		expect(adder.rows).toMatchObject([{ url: 'https://a.example', error: 'rate_limited' }]);
		adder.retry(adder.rows[0].key);
		sent[2].reply(answer(201, { id: 1 }));
		await settle();
		expect(adder.rows).toEqual([]);
	});

	it('drops the answer for a row that was put away', async () => {
		stub();
		const done = vi.fn(answered);
		const adder = new Adder(false, done);
		adder.add('https://a.example');

		adder.clear();
		sent[0].reply(answer(201, { id: 1 }));
		await settle();

		expect(done).not.toHaveBeenCalled();
		expect(adder.rows).toEqual([]);
	});
});
