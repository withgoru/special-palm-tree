import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import Page from './+page.svelte';

describe('placeholder page', () => {
	it('renders one top-level heading', () => {
		const { body } = render(Page);

		expect(body.match(/<h1>/g)).toHaveLength(1);
		expect(body).toContain('<h1>special-palm-tree</h1>');
	});
});
