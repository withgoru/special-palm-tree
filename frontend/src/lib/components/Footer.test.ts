import { render } from 'svelte/server';
import { describe, expect, it, vi } from 'vitest';
import Footer from './Footer.svelte';

const page = vi.hoisted(() => ({ url: new URL('http://localhost/') }));
vi.mock('$app/state', () => ({ page }));

describe('Footer', () => {
	it.each([
		['/', true],
		['/login', true],
		['/feeds', true],
		['/feeds/import', true],
		['/reader', true],
		['/settings', true],
		['/posts', false],
		['/links', false]
	])('on %s is shown: %s', (path, shown) => {
		page.url = new URL(path, 'http://localhost');

		const { body } = render(Footer);

		expect(body.includes('<footer')).toBe(shown);
	});

	// The menu below keeps clear of the home indicator; without it the footer has to.
	it.each([
		['/', 'pb-[calc(', 'wide:pb-[calc('],
		['/login', 'pb-[calc(', 'wide:pb-[calc('],
		['/settings', 'wide:pb-[calc(', ' pb-[calc(']
	])('on %s keeps clear of the home indicator', (path, has, lacks) => {
		page.url = new URL(path, 'http://localhost');

		const { body } = render(Footer);

		expect(body).toContain(has);
		expect(body).not.toContain(lacks);
	});
});
