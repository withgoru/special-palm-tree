import { describe, expect, it, vi } from 'vitest';
import { overwriteGetLocale } from '#lib/paraglide/runtime.js';
import { getSession } from './auth';
import { getWebhook, removeWebhook, saveLocale, saveWebhook, webhookProblem } from './webhook';

overwriteGetLocale(() => 'en');

const answer = (status: number, body: unknown) =>
	vi.fn<typeof fetch>(async () => new Response(JSON.stringify(body), { status }));

describe('webhook calls', () => {
	it('uses the routes of the API', async () => {
		const fetcher = answer(200, { webhook_status: 'ok', webhook_last4: 'WXYZ' });

		await getWebhook(fetcher);
		await saveWebhook(fetcher, 'u');
		await removeWebhook(fetcher);
		await saveLocale(fetcher, 'ko');

		const headers = { 'Content-Type': 'application/json' };
		expect(fetcher.mock.calls).toEqual([
			['/api/me', undefined],
			['/api/me/webhook', { method: 'PUT', headers, body: '{"url":"u"}' }],
			['/api/me/webhook', { method: 'DELETE' }],
			['/api/me/locale', { method: 'PUT', headers, body: '{"locale":"ko"}' }]
		]);
	});

	it.each([
		[401, null, 'unauthorized'],
		[422, { error: 'webhook_rejected' }, 'webhook_rejected'],
		[200, {}, '']
	])('maps %i %j to %j', async (status, body, error) => {
		expect(await saveWebhook(answer(status, body), 'u')).toEqual({ ok: false, error });
	});

	it('has a text for each error and falls back for the rest', () => {
		const later = webhookProblem('');
		for (const code of [
			'invalid_webhook_url',
			'invalid_request',
			'webhook_rejected',
			'rate_limited',
			'webhook_changed'
		]) {
			expect(webhookProblem(code)).not.toBe(later);
		}
		expect(webhookProblem('discord_unavailable')).toBe(later);
		expect(webhookProblem('constructor')).toBe(later);
	});

	it('marks a session whose webhook is broken', async () => {
		const fetcher = answer(200, { locale: 'en', webhook_status: 'invalid' });

		expect(await getSession(fetcher)).toEqual({ state: 'in', locale: 'en', disconnected: true });
	});
});

describe('an unreadable webhook', () => {
	it('is told apart from a refused one', async () => {
		const fetcher = answer(200, { locale: 'en', webhook_status: 'unreadable' });

		expect(await getSession(fetcher)).toEqual({ state: 'in', locale: 'en', unreadable: true });
		expect(await getWebhook(fetcher)).toMatchObject({ ok: true });
	});
});
