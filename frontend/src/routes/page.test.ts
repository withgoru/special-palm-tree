import type { Component } from 'svelte';
import { render } from 'svelte/server';
import { describe, expect, it, vi } from 'vitest';
import Feeds from './feeds/+page.svelte';
import Import from './feeds/import/+page.svelte';
import Landing from './+page.svelte';
import Links from './links/+page.svelte';
import Items from './posts/+page.svelte';
import Reader from './reader/+page.svelte';
import Settings from './settings/+page.svelte';

// Outside SvelteKit there is no address of a page.
vi.mock('$app/state', () => ({ page: { url: new URL('http://localhost/reader') } }));

describe('pages', () => {
	it.each<[string, Component, string]>([
		// The landing page's heading is the logo, named by its text alternative.
		['/', Landing, '[\\s\\S]*<img[^>]*alt="Snagfeed"[\\s\\S]*'],
		['/posts', Items, 'Posts'],
		['/links', Links, 'Links'],
		['/feeds', Feeds, 'Feeds'],
		['/feeds/import', Import, 'Import OPML'],
		['/settings', Settings, 'Settings'],
		['/reader', Reader, 'Reader']
	])('%s renders one top-level heading', (_path, Page, heading) => {
		const { body } = render(Page);

		expect(body.match(/<h1[\s>]/g)).toHaveLength(1);
		expect(body).toMatch(new RegExp(`<h1[^>]*>${heading}</h1>`));
	});
});
