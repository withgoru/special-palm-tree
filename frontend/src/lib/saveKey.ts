/** The save-only key of the iPhone Shortcut (backend/src/api/me.py and shortcut.py). */

import { call } from '#lib/feeds.js';

type Fetch = typeof fetch;

export interface SaveKey {
	/** Unix seconds. */
	created_at: number;
	last_used_at: number | null;
}

export interface SaveKeyState {
	key: SaveKey | null;
	/** The Owner's ready-made Shortcut, if one is set. */
	shortcut_url: string | null;
}

const isState = (data: unknown) => (data as SaveKeyState | null)?.key !== undefined;
const isSecret = (data: unknown) =>
	typeof (data as { secret?: unknown } | null)?.secret === 'string';

const PATH = '/api/me/save-key';

export function getSaveKey(fetcher: Fetch) {
	return call<SaveKeyState>(fetcher, PATH, isState);
}

/** The answer is the only place the key is ever shown. */
export function newSaveKey(fetcher: Fetch) {
	return call<{ secret: string; created_at: number }>(fetcher, PATH, isSecret, { method: 'POST' });
}

export function revokeSaveKey(fetcher: Fetch) {
	return call<unknown>(fetcher, PATH, () => true, { method: 'DELETE' });
}

/** "today", "yesterday", else the date. Times are unix seconds, now is in milliseconds. */
export function dayText(seconds: number, now: number, locale: string) {
	const then = new Date(seconds * 1000);
	const today = new Date(now);
	const day = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
	const days = Math.round((day(today) - day(then)) / 86_400_000);
	if (days <= 1) {
		const relative = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' });
		return relative.format(-Math.max(0, days), 'day');
	}
	return new Intl.DateTimeFormat(locale, {
		year: then.getFullYear() === today.getFullYear() ? undefined : 'numeric',
		month: 'long',
		day: 'numeric'
	}).format(then);
}
