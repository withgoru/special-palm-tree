import { describe, expect, it, vi } from 'vitest';
import { fetchPage } from './page.js';

const answering = (response: Response) => vi.fn<typeof fetch>(async () => response);

describe('fetchPage', () => {
	it('posts, and gives the bytes and the charset', async () => {
		const fetcher = answering(
			new Response('hi', { headers: { 'Content-Type': 'text/plain; charset=euc-kr' } })
		);

		const page = await fetchPage(fetcher, 7);

		expect(fetcher).toHaveBeenCalledWith('/api/items/7/page', { method: 'POST' });
		expect(page).toEqual({ ok: true, bytes: new TextEncoder().encode('hi'), charset: 'euc-kr' });
	});

	it.each([
		[Response.json({ error: 'too_large' }, { status: 422 }), 'too_large'],
		[Response.json({ error: 'unauthorized' }, { status: 401 }), 'unauthorized'],
		[new Response('gateway', { status: 502 }), '']
	])('gives the code of a refusal', async (response, error) => {
		expect(await fetchPage(answering(response), 1)).toEqual({ ok: false, error });
	});
});
