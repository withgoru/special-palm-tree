/** The /api/items calls (backend/src/api/items.py) and how the list shows them. */

import { call } from '#lib/feeds.js';

type Fetch = typeof fetch;

export type Filter = 'unread' | 'all';
export type Day = 'today' | 'yesterday' | 'earlier';

export interface Item {
	id: number;
	feed_id: number;
	source: string;
	url: string;
	title: string;
	summary: string;
	time: number;
	read: boolean;
}

export interface ItemPage {
	items: Item[];
	next_cursor: string | null;
	/** The server's time of this reading. */
	time: number;
	/** Null after the first page. */
	unread: number | null;
}

const isPage = (data: unknown) => Array.isArray((data as ItemPage | null)?.items);

const json = (method: string, body: object) => ({
	method,
	headers: { 'Content-Type': 'application/json' },
	body: JSON.stringify(body)
});

export function listItems(fetcher: Fetch, filter: Filter, feedId?: number, cursor?: string) {
	const query = new URLSearchParams({ filter });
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

/** The address if it may be a link: feed data is not trusted. */
export function webUrl(url: string) {
	return /^https?:\/\//i.test(url) && URL.canParse(url) ? url : undefined;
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
