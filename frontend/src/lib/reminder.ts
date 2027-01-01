/** Memos and reminders of links: the calls (backend/src/api/items.py, me.py) and their texts. */

import { call } from '#lib/feeds.js';
import type { Item } from '#lib/items.js';
import { m } from '#lib/paraglide/messages.js';

type Fetch = typeof fetch;

export const MAX_MEMO = 200;

/** What the link list says about reminders. */
export interface Remind {
	/** HH:MM, in time_zone. */
	time: string;
	/** Null: none was set yet. */
	time_zone: string | null;
	/** A webhook that can be sent to. */
	connected: boolean;
	/** A reminder is still to come. */
	waiting: boolean;
}

export type Note = Pick<Item, 'memo' | 'remind_on' | 'remind_status' | 'read'> & {
	remind: Remind;
};

/**
 * What the list says about reminders once a link is gone. Only the server knows whether
 * others wait, on this page or a later one, so it is asked if the link's one was waiting.
 */
export async function remindWithout(
	gone: Pick<Item, 'remind_status'>,
	remind: Remind | undefined,
	read: () => Promise<{ ok: true; data: { remind?: Remind } } | { ok: false }>
) {
	if (!remind || gone.remind_status !== 'waiting') return remind;
	const result = await read();
	return result.ok ? (result.data.remind ?? remind) : remind;
}

export interface ReminderTime {
	remind_time: string;
	time_zone: string | null;
}

const json = (method: string, body: object): RequestInit => ({
	method,
	headers: { 'Content-Type': 'application/json' },
	body: JSON.stringify(body)
});

export function saveNote(fetcher: Fetch, id: number, memo: string, remindOn: string | null) {
	const body = { memo, remind_on: remindOn, time_zone: browserZone() };
	const isNote = (data: unknown) => typeof (data as Note | null)?.memo === 'string';
	return call<Note>(fetcher, `/api/items/${id}/note`, isNote, json('PATCH', body));
}

const isTime = (data: unknown) => typeof (data as ReminderTime | null)?.remind_time === 'string';

export function getReminderTime(fetcher: Fetch) {
	return call<ReminderTime>(fetcher, '/api/me', isTime);
}

export function saveReminderTime(fetcher: Fetch, time: string, timeZone: string) {
	const body = { time, time_zone: timeZone };
	return call<ReminderTime>(fetcher, '/api/me/reminder', isTime, json('PUT', body));
}

export function browserZone() {
	return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/** The date and the HH:MM of a moment in a zone; the device's if the zone is unknown to it. */
export function momentIn(zone: string | null, now: number) {
	const options: Intl.DateTimeFormatOptions = {
		year: 'numeric',
		month: '2-digit',
		day: '2-digit',
		hour: '2-digit',
		minute: '2-digit',
		hourCycle: 'h23'
	};
	let format: Intl.DateTimeFormat;
	try {
		format = new Intl.DateTimeFormat('en-US', { ...options, timeZone: zone ?? undefined });
	} catch {
		format = new Intl.DateTimeFormat('en-US', options);
	}
	const parts = Object.fromEntries(format.formatToParts(now).map((p) => [p.type, p.value]));
	return {
		date: `${parts.year}-${parts.month}-${parts.day}`,
		time: `${parts.hour}:${parts.minute}`
	};
}

/** A YYYY-MM-DD as the reader says it, with the year if it is not this one. */
export function dateText(date: string, today: string, locale: string) {
	return new Intl.DateTimeFormat(locale, {
		year: date.slice(0, 4) === today.slice(0, 4) ? undefined : 'numeric',
		month: 'short',
		day: 'numeric',
		timeZone: 'UTC'
	}).format(new Date(`${date}T00:00:00Z`));
}

export function clockText(time: string, locale: string) {
	return new Intl.DateTimeFormat(locale, {
		hour: 'numeric',
		minute: '2-digit',
		timeZone: 'UTC'
	}).format(new Date(`1970-01-01T${time}:00Z`));
}

/** The line of a row about its reminder. */
export function reminderText(
	item: Pick<Item, 'remind_on' | 'remind_status'>,
	today: string,
	locale: string
) {
	if (!item.remind_on) return '';
	const date = dateText(item.remind_on, today, locale);
	if (item.remind_status === 'missed') return m.remind_missed({ date });
	if (item.remind_status === 'sent') return m.remind_sent({ date });
	if (item.remind_status === 'read') return m.remind_read({ date });
	return m.remind_waiting({ date });
}
