import { describe, expect, it, vi } from 'vitest';
import { dayText, getSaveKey, newSaveKey, revokeSaveKey } from './saveKey';

const answer = (status: number, body: unknown) =>
	vi.fn<typeof fetch>(async () => new Response(JSON.stringify(body), { status }));

describe('save key calls', () => {
	it('uses the routes of the API', async () => {
		const fetcher = answer(200, { key: null, shortcut_url: null, secret: 's' });

		await getSaveKey(fetcher);
		await newSaveKey(fetcher);
		await revokeSaveKey(fetcher);

		expect(fetcher.mock.calls).toEqual([
			['/api/me/save-key', undefined],
			['/api/me/save-key', { method: 'POST' }],
			['/api/me/save-key', { method: 'DELETE' }]
		]);
	});

	it('takes no answer without the key', async () => {
		expect(await newSaveKey(answer(201, {}))).toEqual({ ok: false, error: '' });
		expect(await getSaveKey(answer(200, {}))).toEqual({ ok: false, error: '' });
	});
});

describe('dayText', () => {
	const now = new Date(2027, 0, 10, 12).getTime();
	const at = (year: number, month: number, day: number) =>
		new Date(year, month, day, 23).getTime() / 1000;

	it.each([
		['ko', at(2027, 0, 10), '오늘'],
		['en', at(2027, 0, 10), 'today'],
		['en', at(2027, 0, 9), 'yesterday'],
		['ko', at(2027, 0, 1), '1월 1일'],
		['en', at(2026, 11, 31), 'December 31, 2026']
	])('%s', (locale, seconds, text) => {
		expect(dayText(seconds, now, locale)).toBe(text);
	});
});
