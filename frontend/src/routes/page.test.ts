import type { Component } from 'svelte';
import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import Feeds from './feeds/+page.svelte';
import Landing from './+page.svelte';
import Items from './posts/+page.svelte';
import Reader from './reader/+page.svelte';
import ReaderTest from './reader-test/+page.svelte';
import Settings from './settings/+page.svelte';

describe('pages', () => {
	it.each<[string, Component, string]>([
		['/', Landing, 'special-palm-tree'],
		['/posts', Items, 'Posts'],
		['/feeds', Feeds, 'Feeds'],
		['/settings', Settings, 'Settings'],
		['/reader', Reader, 'Reader'],
		['/reader-test', ReaderTest, 'Extraction test']
	])('%s renders one top-level heading', (_path, Page, heading) => {
		const { body } = render(Page);

		expect(body.match(/<h1[\s>]/g)).toHaveLength(1);
		expect(body).toMatch(new RegExp(`<h1[^>]*>${heading}</h1>`));
	});
});
