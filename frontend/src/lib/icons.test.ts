import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import Plus from '~icons/iconoir/plus';

describe('icons', () => {
	it('bundles Iconoir icons as inline SVG', () => {
		expect(render(Plus).body).toContain('<svg');
	});
});
