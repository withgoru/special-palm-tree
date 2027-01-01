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
	direct: false,
	link: false,
	pending: false,
	memo: '',
	remind_on: null,
	remind_status: null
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

describe('ItemRow link', () => {
	const link = { feed_id: null, source: '', saved_id: 1, direct: true, link: true };
	const reader = { kept: false, keeping: false, done: false };

	it('shows the domain and the description, and is deleted, not unsaved', () => {
		const body = row({ ...link, url: 'https://www.example.com/a' }, { reader });

		expect(body).toContain('<bdi>example.com</bdi>');
		expect(body).toContain('<bdi>https://www.example.com/a</bdi>');
		expect(body).toContain('aria-label="Delete: A post"');
		expect(body).not.toContain('aria-expanded=');
		expect(body).not.toContain('max-wide:hidden');
		expect(body).toContain('aria-label="Keep in Reader: A post"');
		expect(row(link, { reader: { ...reader, kept: true } })).toContain('aria-label="Read: A post"');
	});

	it('has its keep icon just before the trash icon, which a tooltip explains', () => {
		const download = row(link, { reader });
		const kept = row(link, { reader: { ...reader, kept: true } });
		const keeping = row(link, { reader: { ...reader, keeping: true } });

		expect(download).not.toContain('>Keep in Reader<');
		expect(download.indexOf('Keep in Reader: A post')).toBeLessThan(
			download.indexOf('Delete: A post')
		);
		expect(download).toContain('title="Keep in Reader: A post"');
		expect(kept).toContain('title="Kept in the Reader · open it"');
		expect(keeping).toContain('aria-label="Keeping: A post"');
		expect(keeping).toContain('aria-disabled="true"');
		expect(keeping).toContain('animate-spin');
	});

	it('says that it is being read, and cannot be kept until then', () => {
		const url = 'https://a.com/p';
		const body = row({ ...link, url, title: url, summary: '', pending: true }, { reader });

		expect(body).toContain('Getting details');
		expect(body).toContain('aria-disabled="true"');
		expect(body).toContain('aria-describedby="pending-1"');
		expect(row(link, { reader })).not.toContain('Getting details');
	});

	it.each(['https://naver.com/a', 'https://m.blog.naver.com./someone/1'])(
		'offers the original only for %s',
		(url) => {
			const body = row({ ...link, url }, { reader });

			expect(body).toContain('aria-label="Open original: A post"');
			expect(body).not.toContain('Reader');
		}
	);

	it('keeps the Reader button on a Naver post and on a look-alike link', () => {
		expect(row({ url: 'https://blog.naver.com/someone/1' }, { reader })).toContain('Keep in');
		expect(row({ ...link, url: 'https://notnaver.com/a' }, { reader })).toContain('Keep in');
	});
});

describe('ItemRow memo and reminder', () => {
	const link = { feed_id: null, source: '', saved_id: 1, direct: true, link: true };
	const noted = { ...link, memo: '<b>later</b>', remind_on: '2027-03-02' };

	it('shows both and offers editing', () => {
		const body = row({ ...noted, remind_status: 'waiting' }, { onedit: () => {} });

		expect(body).toContain('&lt;b>later&lt;/b>');
		expect(body).toMatch(/Reminder (Mar 2|2 Mar)/);
		expect(body).toContain('aria-label="Edit memo and reminder: A post"');
		expect(body).toContain('aria-expanded="false"');
	});

	it('marks a missed reminder', () => {
		expect(row({ ...noted, remind_status: 'missed' })).toContain('· missed');
	});

	it('has neither for a post, nor an edit button without a handler', () => {
		expect(row({}, { onedit: () => {} })).not.toContain('Edit memo');
		expect(row(link)).not.toContain('Edit memo');
		expect(row(link)).not.toContain('Reminder');
	});
});
