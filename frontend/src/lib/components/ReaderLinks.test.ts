import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import ReaderLinks from './ReaderLinks.svelte';

const form = (offline: boolean) => render(ReaderLinks, { props: { account: 'a', offline } }).body;

describe('ReaderLinks', () => {
	it('takes an address', () => {
		const body = form(false);

		expect(body).toContain('id="reader-address"');
		expect(body).not.toMatch(/<input[^>]*\sdisabled=""/);
		expect(body).not.toContain('offline');
	});

	it('takes none offline, and says why', () => {
		const body = form(true);

		expect(body).toMatch(/<input[^>]*\sdisabled=""/);
		expect(body).toMatch(/<button[^>]*\sdisabled=""/);
		expect(body).toContain('aria-describedby="reader-add-offline"');
		expect(body).toContain('Addresses cannot be saved or listed while offline.');
	});
});
