import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import LinkEditor from './LinkEditor.svelte';
import type { Item } from '#lib/items.js';

const item = { id: 4, title: 'A link', memo: 'note', remind_on: '2027-03-02' } as Item;
const remind = { time: '08:30', time_zone: 'Asia/Seoul', connected: true, waiting: true };

function editor(values: Partial<Item> = {}, connected = true) {
	return render(LinkEditor, {
		props: {
			item: { ...item, ...values },
			remind: { ...remind, connected },
			now: Date.UTC(2027, 0, 1),
			onsave: async () => undefined,
			oncancel: () => {}
		}
	}).body;
}

describe('LinkEditor', () => {
	it('has a labelled memo and date, from today in the zone on', () => {
		const body = editor();

		expect(body).toContain('for="memo-4"');
		expect(body).toContain('maxlength="200"');
		expect(body).toContain('for="remind-4"');
		expect(body).toContain('min="2027-01-01"');
		expect(body).toContain('8:30');
		expect(body).toContain('Clear date');
	});

	it('ties the date to its hint and to the place of its error', () => {
		const body = editor();

		expect(body).toContain('aria-describedby="remind-hint-4 remind-error-4"');
		expect(body).toContain('id="remind-error-4"');
		expect(body).toContain('aria-invalid="false"');
	});

	it('says when nothing can be sent', () => {
		expect(editor({}, false)).toContain('Discord is not connected');
		expect(editor()).not.toContain('Discord is not connected');
	});

	it('offers no clearing without a date', () => {
		expect(editor({ remind_on: null })).not.toContain('Clear date');
	});
});
