import { describe, expect, it, vi } from 'vitest';
import {
	clockText,
	dateText,
	momentIn,
	reminderText,
	remindWithout,
	saveNote
} from './reminder.js';
import { overwriteGetLocale } from '#lib/paraglide/runtime.js';

overwriteGetLocale(() => 'en');

describe('momentIn', () => {
	// 2027-03-01T23:30:00Z
	const now = Date.UTC(2027, 2, 1, 23, 30);

	it('gives the date and time of the zone', () => {
		expect(momentIn('Asia/Seoul', now)).toEqual({ date: '2027-03-02', time: '08:30' });
		expect(momentIn('America/New_York', now)).toEqual({ date: '2027-03-01', time: '18:30' });
	});

	it('falls back to the zone of the device for one it does not know', () => {
		expect(momentIn('Mars/Base', now)).toEqual(momentIn(null, now));
	});
});

describe('texts', () => {
	it('names a date, with the year only if it is another one', () => {
		expect(dateText('2027-03-02', '2027-01-01', 'en')).toBe('Mar 2');
		expect(dateText('2028-03-02', '2027-01-01', 'en')).toBe('Mar 2, 2028');
		expect(clockText('08:30', 'en')).toBe('8:30 AM');
	});

	it.each([
		['waiting', 'Reminder Mar 2'],
		['sent', 'Reminder sent Mar 2'],
		['read', 'Reminder Mar 2 · read, not sent'],
		['missed', 'Reminder Mar 2 · missed']
	] as const)('says that a reminder is %s', (remind_status, text) => {
		expect(reminderText({ remind_on: '2027-03-02', remind_status }, '2027-01-01', 'en')).toBe(text);
	});

	it('is empty without a date', () => {
		expect(reminderText({ remind_on: null, remind_status: null }, '2027-01-01', 'en')).toBe('');
	});
});

describe('saveNote', () => {
	it('sends the memo, the date and the zone of the browser', async () => {
		const fetcher = vi.fn().mockResolvedValue(Response.json({ memo: 'm' }));

		await saveNote(fetcher, 3, 'm', null);

		const [url, init] = fetcher.mock.calls[0];
		expect(url).toBe('/api/items/3/note');
		expect(init.method).toBe('PATCH');
		expect(JSON.parse(init.body)).toEqual({
			memo: 'm',
			remind_on: null,
			time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone
		});
	});
});

describe('remindWithout', () => {
	const remind = { time: '08:30', time_zone: 'UTC', connected: false, waiting: true };
	const none = { ...remind, waiting: false };
	const answer = () => Promise.resolve({ ok: true as const, data: { remind: none } });

	it('asks the server when the gone link had a reminder to come', async () => {
		expect(await remindWithout({ remind_status: 'waiting' }, remind, answer)).toEqual(none);
	});

	it('keeps what it knows otherwise, or without an answer', async () => {
		const read = vi.fn(answer);
		expect(await remindWithout({ remind_status: 'sent' }, remind, read)).toBe(remind);
		expect(await remindWithout({ remind_status: null }, remind, read)).toBe(remind);
		expect(read).not.toHaveBeenCalled();
		const failed = () => Promise.resolve({ ok: false as const });
		expect(await remindWithout({ remind_status: 'waiting' }, remind, failed)).toBe(remind);
	});
});
