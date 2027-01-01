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
	it('lists at once, sends one at a time and keeps what failed', async () => {
		stub();
		const adder = new Adder(true, answered);

		expect(adder.add('https://a.example')).toBe(true);
		expect(adder.add('https://b.example')).toBe(true);
		expect(adder.add('https://a.example')).toBe(false);

		expect(adder.rows.map((row) => row.url)).toEqual(['https://b.example', 'https://a.example']);
		await settle();
		expect(asked()).toEqual(['https://a.example']);

		sent[0].reply(answer(429, { error: 'save_busy' }));
		await settle();
		expect(asked()).toEqual(['https://a.example', 'https://b.example']);
		sent[1].reply(answer(201, { id: 2 }));
		await settle();

		expect(adder.rows).toMatchObject([{ url: 'https://a.example', error: 'save_busy' }]);
		adder.retry(adder.rows[0].key);
		await settle();
		sent[2].reply(answer(201, { id: 1 }));
		await settle();
		expect(adder.rows).toEqual([]);
	});

	it('does not send what was put away before its turn', async () => {
		stub();
		const adder = new Adder(false, answered);
		adder.add('https://a.example');
		adder.add('https://b.example');
		await settle();

		adder.clear();
		sent[0].reply(answer(201, { id: 1 }));
		await settle();

		expect(asked()).toEqual(['https://a.example']);
	});
});
