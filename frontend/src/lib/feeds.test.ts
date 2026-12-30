import { describe, expect, it, vi } from 'vitest';
import { overwriteGetLocale } from '#lib/paraglide/runtime.js';
import {
	addFeed,
	listFeeds,
	problemText,
	removeFeed,
	resumeFeed,
	setNotify,
	timeText
} from './feeds';

overwriteGetLocale(() => 'en');

const answer = (status: number, body: unknown) =>
	vi.fn<typeof fetch>(async () => new Response(JSON.stringify(body), { status }));
const offline = vi.fn<typeof fetch>(async () => {
	throw new TypeError('offline');
});

describe('feed calls', () => {
	it('posts the address as JSON', async () => {
		const fetcher = answer(201, { id: 1 });

		expect(await addFeed(fetcher, 'https://example.com')).toEqual({ ok: true, data: { id: 1 } });
		expect(fetcher).toHaveBeenCalledWith('/api/feeds', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: '{"url":"https://example.com"}'
		});
	});

	it('uses the delete and resume routes', async () => {
		const fetcher = answer(200, { id: 7 });

		await removeFeed(fetcher, 7);
		await resumeFeed(fetcher, 7);

		expect(fetcher.mock.calls).toEqual([
			['/api/feeds/7', { method: 'DELETE' }],
			['/api/feeds/7/resume', { method: 'POST' }]
		]);
	});

	it('patches the notification switch', async () => {
		const fetcher = answer(200, { id: 7, notify: false });

		await setNotify(fetcher, 7, false);

		expect(fetcher).toHaveBeenCalledWith('/api/feeds/7', {
			method: 'PATCH',
			headers: { 'Content-Type': 'application/json' },
			body: '{"notify":false}'
		});
	});

	it.each([
		[401, null, 'unauthorized'],
		[409, { error: 'already_subscribed' }, 'already_subscribed'],
		[502, null, ''],
		[200, {}, '']
	])('maps %i %j to %j', async (status, body, error) => {
		expect(await listFeeds(answer(status, body))).toEqual({ ok: false, error });
	});

	it('fails without a network', async () => {
		expect(await listFeeds(offline)).toEqual({ ok: false, error: '' });
	});
});

describe('problemText', () => {
	it.each([
		'invalid_request',
		'blocked_url',
		'already_subscribed',
		'feed_limit_user',
		'feed_limit_total',
		'rate_limited',
		'not_stopped',
		'resume_limited',
		'feed_not_found',
		'not_feed',
		'invalid_xml',
		'dtd_forbidden',
		'too_large',
		'too_many_redirects',
		'unsupported_encoding',
		'timeout',
		'network',
		'http_404',
		'failed'
	])('has a text of its own for %s', (code) => {
		expect(problemText(code)).not.toBe(problemText(''));
		expect(problemText(code)).not.toContain(code);
	});

	it.each(['', 'forbidden_origin', 'constructor'])('falls back for %j', (code) => {
		expect(problemText(code)).toBe('Please try again in a moment.');
	});
});

describe('timeText', () => {
	const now = new Date(2026, 5, 15, 12, 0).getTime();
	const at = (...date: [number, number, number, number, number]) =>
		new Date(...date).getTime() / 1000;

	it.each([
		[at(2026, 5, 15, 12, 0), 'now'],
		[at(2026, 5, 15, 11, 55), '5 minutes ago'],
		[at(2026, 5, 15, 9, 0), '3 hours ago'],
		[at(2026, 5, 14, 9, 0), 'yesterday'],
		[at(2026, 5, 1, 9, 0), 'Jun 1'],
		[at(2025, 5, 1, 9, 0), 'Jun 1, 2025']
	])('formats %i as %s', (seconds, text) => {
		expect(timeText(seconds, now, 'en')).toBe(text);
	});
});
