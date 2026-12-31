import type { ComponentProps } from 'svelte';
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

function row(values: Partial<Item> = {}, props: Partial<ComponentProps<typeof ItemRow>> = {}) {
	const nothing = () => {};
	return render(ItemRow, {
		props: {
			item: { ...item, ...values },
			now: 0,
			onopen: nothing,
			ontoggle: nothing,
			onsave: nothing,
			ondelete: nothing,
			...props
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

describe('ItemRow Reader', () => {
	const reader = { kept: false, keeping: false, done: false };

	it('offers to keep the post, and says when it is kept', () => {
		expect(row({}, { reader })).toContain('aria-label="Keep in Reader: A post"');
		expect(row({}, { reader: { ...reader, kept: true } })).toContain('aria-label="Kept: A post"');
		expect(row()).not.toContain('Reader');
	});

	it('gives the reason and the original when the site refuses', () => {
		const body = row({}, { reader: { ...reader, error: 'http_403' } });

		expect(body).toContain('This site does not allow keeping it.');
		expect(body).toContain('Read the original');
		expect(body).not.toContain('403');
	});
});
