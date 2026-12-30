/** The /api/me calls for the settings screen (backend/src/api/me.py). */

import { call } from '#lib/feeds.js';
import type { Locale } from '#lib/i18n/locale.js';
import { m } from '#lib/paraglide/messages.js';

type Fetch = typeof fetch;

export interface Webhook {
	/** unreadable: saved, but the server cannot decrypt it. invalid: Discord refused it. */
	webhook_status: 'none' | 'ok' | 'invalid' | 'unreadable';
	/** null: none saved, or the server cannot read it. */
	webhook_last4: string | null;
}

const isWebhook = (data: unknown) =>
	['none', 'ok', 'invalid', 'unreadable'].includes((data as Webhook | null)?.webhook_status ?? '');

const json = (method: string, body: object): RequestInit => ({
	method,
	headers: { 'Content-Type': 'application/json' },
	body: JSON.stringify(body)
});

export function getWebhook(fetcher: Fetch) {
	return call<Webhook>(fetcher, '/api/me', isWebhook);
}

/** Sends a test message, and saves the address only if Discord took it. */
export function saveWebhook(fetcher: Fetch, url: string) {
	return call<Webhook>(fetcher, '/api/me/webhook', isWebhook, json('PUT', { url }));
}

export function removeWebhook(fetcher: Fetch) {
	return call<unknown>(fetcher, '/api/me/webhook', () => true, { method: 'DELETE' });
}

export function saveLocale(fetcher: Fetch, locale: Locale) {
	return call<unknown>(fetcher, '/api/me/locale', () => true, json('PUT', { locale }));
}

const problems: Record<string, () => string> = {
	invalid_webhook_url: m.webhook_error_format,
	// The API answers invalid_request for an address that is far too long.
	invalid_request: m.webhook_error_format,
	webhook_rejected: m.webhook_error_rejected,
	rate_limited: m.webhook_error_rate,
	webhook_changed: m.webhook_error_changed
};

/** The text for an error code. Anything else is "try again later". */
export function webhookProblem(code: string) {
	return Object.hasOwn(problems, code) ? problems[code]() : m.error_failed();
}
