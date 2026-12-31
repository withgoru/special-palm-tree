/** The /api/feeds calls (backend/src/api/feeds.py) and what their answers mean. */

import { m } from '#lib/paraglide/messages.js';

type Fetch = typeof fetch;

export interface Feed {
	id: number;
	url: string;
	title: string | null;
	status: 'pending' | 'ok' | 'error' | 'stopped';
	last_error: string | null;
	last_success_at: number | null;
	notify: boolean;
}

/**
 * error is the code of the API, or '' when there was no usable answer. details: what else the
 * API said with it.
 */
export type Result<T> =
	{ ok: true; data: T } | { ok: false; error: string; details?: Record<string, unknown> };

export async function call<T>(
	fetcher: Fetch,
	path: string,
	valid: (data: unknown) => boolean,
	init?: RequestInit
): Promise<Result<T>> {
	try {
		const response = await fetcher(path, init);
		if (response.status === 401) return { ok: false, error: 'unauthorized' };
		const data: unknown = await response.json().catch(() => null);
		if (response.ok) {
			return valid(data) ? { ok: true, data: data as T } : { ok: false, error: '' };
		}
		const { error, ...details } = (data ?? {}) as Record<string, unknown>;
		return {
			ok: false,
			error: typeof error === 'string' ? error : '',
			...(Object.keys(details).length > 0 && { details })
		};
	} catch {
		return { ok: false, error: '' };
	}
}

const isFeed = (data: unknown) => typeof (data as Feed | null)?.id === 'number';
const isList = (data: unknown) => Array.isArray((data as { feeds?: unknown } | null)?.feeds);

export function listFeeds(fetcher: Fetch) {
	return call<{ feeds: Feed[] }>(fetcher, '/api/feeds', isList);
}

export function addFeed(fetcher: Fetch, url: string) {
	return call<Feed>(fetcher, '/api/feeds', isFeed, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ url })
	});
}

export function removeFeed(fetcher: Fetch, id: number) {
	return call<unknown>(fetcher, `/api/feeds/${id}`, () => true, { method: 'DELETE' });
}

export function resumeFeed(fetcher: Fetch, id: number) {
	return call<Feed>(fetcher, `/api/feeds/${id}/resume`, isFeed, { method: 'POST' });
}

export function setNotify(fetcher: Fetch, id: number, notify: boolean) {
	return call<Feed>(fetcher, `/api/feeds/${id}`, isFeed, {
		method: 'PATCH',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ notify })
	});
}

const problems: Record<string, () => string> = {
	// The API answers invalid_request for an address that is empty or too long.
	invalid_request: m.feed_error_address,
	blocked_url: m.feed_error_address,
	already_subscribed: m.feed_error_already,
	feed_limit_user: m.feed_error_limit_user,
	feed_limit_total: m.feed_error_limit_total,
	rate_limited: m.feed_error_rate,
	not_stopped: m.feed_error_not_stopped,
	resume_limited: m.feed_error_resume_limited,
	feed_not_found: m.feed_error_none_found,
	not_feed: m.feed_error_not_feed,
	invalid_xml: m.feed_error_broken,
	dtd_forbidden: m.feed_error_broken,
	too_large: m.feed_error_too_large,
	too_many_redirects: m.feed_error_redirects,
	unsupported_encoding: m.feed_error_encoding,
	timeout: m.feed_error_timeout,
	network: m.feed_error_network,
	failed: m.feed_error_fetch
};

/** The text for an error code or a last_error. Codes themselves are never shown. */
export function problemText(code: string) {
	const status = /^http_(\d{3})$/.exec(code)?.[1];
	if (status) return m.feed_error_http({ status });
	return Object.hasOwn(problems, code) ? problems[code]() : m.error_failed();
}

/** "3 hours ago" today, "yesterday", and a date before that. Times are unix seconds. */
export function timeText(seconds: number, now: number, locale: string) {
	const then = new Date(seconds * 1000);
	const today = new Date(now);
	const relative = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' });
	const minutes = Math.max(0, Math.floor((now - then.getTime()) / 60_000));
	if (minutes < 1) return relative.format(0, 'second');
	if (minutes < 60) return relative.format(-minutes, 'minute');
	const day = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
	const days = Math.round((day(today) - day(then)) / 86_400_000);
	if (days <= 0) return relative.format(-Math.floor(minutes / 60), 'hour');
	if (days === 1) return relative.format(-1, 'day');
	return new Intl.DateTimeFormat(locale, {
		year: then.getFullYear() === today.getFullYear() ? undefined : 'numeric',
		month: 'short',
		day: 'numeric'
	}).format(then);
}
