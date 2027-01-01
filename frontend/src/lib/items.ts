/** The /api/items calls (backend/src/api/items.py) and how the list shows them. */

import { call } from '#lib/feeds.js';
import type { Remind } from '#lib/reminder.js';
import { m } from '#lib/paraglide/messages.js';

type Fetch = typeof fetch;

export type Filter = 'unread' | 'all' | 'saved' | 'links';
export type Day = 'today' | 'yesterday' | 'earlier';

export interface Item {
	id: number;
	/** Null: a saved item. */
	feed_id: number | null;
	source: string;
	url: string;
	title: string;
	summary: string;
	time: number;
	read: boolean;
	/** The saved item of this address. */
	saved_id: number | null;
	/** That item is not a copy of a post: removing it needs a confirmation. */
	direct: boolean;
	/** That item is a link: an address added by hand. Links are listed apart. */
	link: boolean;
	/** A link whose page the server has yet to read: its title is its address meanwhile. */
	pending: boolean;
	/** Of a link. */
	memo: string;
	/** YYYY-MM-DD: when a link is sent again. */
	remind_on: string | null;
	/** missed: its day is over, or nothing could be sent then. */
	remind_status: 'waiting' | 'sent' | 'missed' | 'read' | null;
}

export interface ItemPage {
	items: Item[];
	next_cursor: string | null;
	/** The server's time of this reading. */
	time: number;
	/** Null after the first page. */
	unread: number | null;
	has_saved: boolean;
	/** Of the link list only. */
	remind?: Remind;
}

const isPage = (data: unknown) => Array.isArray((data as ItemPage | null)?.items);

const json = (method: string, body: object) => ({
	method,
	headers: { 'Content-Type': 'application/json' },
	body: JSON.stringify(body)
});

/** unread: of "links" only; the other filters say it by their name. */
export function listItems(
	fetcher: Fetch,
	filter: Filter,
	feedId?: number,
	cursor?: string,
	unread = false
) {
	const query = new URLSearchParams({ filter });
	if (unread) query.set('unread', 'true');
	if (feedId !== undefined) query.set('feed_id', String(feedId));
	if (cursor !== undefined) query.set('cursor', cursor);
	return call<ItemPage>(fetcher, `/api/items?${query}`, isPage);
}

export function setRead(fetcher: Fetch, id: number, read: boolean) {
	return call<unknown>(fetcher, `/api/items/${id}`, () => true, json('PATCH', { read }));
}

export function markAllRead(
	fetcher: Fetch,
	filter: Filter,
	feedId: number | undefined,
	before: number
) {
	const body = { filter, feed_id: feedId, before };
	return call<unknown>(fetcher, '/api/items/read-all', () => true, json('POST', body));
}

/** notify false: nothing is sent to Discord. */
export function saveUrl(fetcher: Fetch, url: string, notify = true) {
	const isItem = (data: unknown) => typeof (data as Item | null)?.id === 'number';
	const body = notify ? { url } : { url, notify };
	// keepalive: it is stored even if the tab is closed before the answer.
	const init = { ...json('POST', body), keepalive: true };
	return call<Item>(fetcher, '/api/items', isItem, init);
}

/** The saved item that an already_saved answer names. */
export function alreadySaved(result: Awaited<ReturnType<typeof saveUrl>>) {
	if (result.ok || result.error !== 'already_saved') return undefined;
	const { id, url } = result.details ?? {};
	return typeof id === 'number' && typeof url === 'string' ? { id, url } : undefined;
}

export function savePost(fetcher: Fetch, id: number) {
	const isSaved = (data: unknown) => typeof (data as Item | null)?.saved_id === 'number';
	const path = `/api/items/${id}/save`;
	return call<{ saved_id: number; direct: boolean }>(fetcher, path, isSaved, { method: 'POST' });
}

export function unsavePost(fetcher: Fetch, id: number) {
	return call<unknown>(fetcher, `/api/items/${id}/save`, () => true, { method: 'DELETE' });
}

export function deleteSaved(fetcher: Fetch, id: number) {
	return call<unknown>(fetcher, `/api/items/${id}`, () => true, { method: 'DELETE' });
}

const problems: Record<string, () => string> = {
	// The API answers invalid_request for an address that is empty or too long.
	invalid_request: m.save_error_address,
	blocked_url: m.save_error_address,
	already_saved: m.save_error_already,
	save_limit: m.save_error_limit,
	rate_limited: m.save_error_rate
};

/** The text for an error code of saving. Codes themselves are never shown. */
export function saveProblem(code: string) {
	return Object.hasOwn(problems, code) ? problems[code]() : m.error_failed();
}

/** The address if it may be a link: feed data is not trusted. */
export function webUrl(url: string) {
	return /^https?:\/\//i.test(url) && URL.canParse(url) ? url : undefined;
}

/** The domain of an address as a link row shows it; the address itself if it has none. */
export function domainOf(url: string) {
	return webUrl(url) ? new URL(url).hostname.replace(/^www\./, '') : url;
}

/** Naver refuses to be fetched, so a link there is opened at its source only. */
export function isNaver(url: string) {
	if (!webUrl(url)) return false;
	const host = new URL(url).hostname.replace(/\.$/, '');
	return host === 'naver.com' || host.endsWith('.naver.com');
}

/** The group of a time, by the days of this device. */
export function dayOf(seconds: number, now: number): Day {
	const day = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
	const days = (day(new Date(now)) - day(new Date(seconds * 1000))) / 86_400_000;
	if (days <= 0) return 'today';
	return days === 1 ? 'yesterday' : 'earlier';
}

/** Splits a list that is ordered newest first. */
export function byDay(items: Item[], now: number) {
	const groups: { day: Day; items: Item[] }[] = [];
	for (const item of items) {
		const day = dayOf(item.time, now);
		const last = groups.at(-1);
		if (last?.day === day) last.items.push(item);
		else groups.push({ day, items: [item] });
	}
	return groups;
}

/**
 * The list on screen with what arrived since it was read, taken from its first page read again.
 * Its time, up to which "read all" marks, moves only together with those rows.
 */
export function catchUp(list: ItemPage, fresh: ItemPage): ItemPage {
	const shown = new Set(list.items.map((item) => item.id));
	// None in common and more to come: rows between the two may be missing.
	if (fresh.next_cursor && !fresh.items.some((item) => shown.has(item.id))) return fresh;
	const added = fresh.items.filter((item) => !shown.has(item.id));
	const items = [...added, ...list.items].sort((a, b) => b.time - a.time || b.id - a.id);
	// An answer that is older than one already taken adds nothing.
	if (fresh.time < list.time) return { ...list, items };
	return { ...list, items, time: fresh.time, unread: fresh.unread, remind: fresh.remind };
}

/** Fills in the links whose pages were read meanwhile. The rows stay where they are. */
export function fillPending(items: Item[], fresh: Item[]) {
	const found = new Map(fresh.map((item) => [item.id, item]));
	for (const item of items) {
		const read = found.get(item.id);
		if (!item.pending || !read || read.pending) continue;
		const { url, title, summary } = read;
		Object.assign(item, { url, title, summary, pending: false });
	}
}

/** Opening a link marks it read: a reminder is only for one still unread. */
export async function markOpened(fetcher: Fetch, item: Item) {
	if (item.read) return;
	item.read = true;
	const result = await setRead(fetcher, item.id, true);
	// So that opening it again tries again.
	if (!result.ok) item.read = false;
	return result;
}
