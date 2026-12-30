import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import ItemRow from './ItemRow.svelte';
import type { Item } from '#lib/items.js';

const item: Item = {
	id: 1,
	feed_id: 2,
	source: 'Blog',
	url: 'https://example.com/a',
	title: 'A post',
	summary: 'What it says',
	time: 0,
	read: false,
	saved_id: null,
	direct: false
};

function row(values: Partial<Item> = {}) {
	const nothing = () => {};
	return render(ItemRow, {
		props: {
			item: { ...item, ...values },
			now: 0,
			onopen: nothing,
			ontoggle: nothing,
			onsave: nothing,
			ondelete: nothing
		}
	}).body;
}

describe('ItemRow summary', () => {
	it('starts collapsed with a named toggle', () => {
		const body = row();

		expect(body).toContain('aria-label="Summary: A post"');
		expect(body).toContain('aria-expanded="false"');
		expect(body).toContain('aria-controls="summary-1"');
		expect(body).toContain('id="summary-1"');
		expect(body).toContain('max-wide:hidden');
	});

	it('has no toggle without a summary', () => {
		const body = row({ summary: '' });

		expect(body).not.toContain('aria-expanded=');
		expect(body).not.toContain('summary-1');
	});
});
