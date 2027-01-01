import { createRawSnippet } from 'svelte';
import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import { overwriteGetLocale } from '#lib/paraglide/runtime.js';
import SaveKeySetting from './SaveKeySetting.svelte';
import ShortcutSteps from './ShortcutSteps.svelte';

const address = createRawSnippet(() => ({ render: () => '<code>address</code>' }));

describe('ShortcutSteps', () => {
	it.each(['ko', 'en'] as const)('names what the request needs, in %s', (locale) => {
		overwriteGetLocale(() => locale);

		const { body } = render(ShortcutSteps, { props: { address } });

		expect(body.match(/<li/g)).toHaveLength(8);
		for (const name of ['POST', 'Authorization', 'Bearer', 'JSON', 'url', 'message']) {
			expect(body).toContain(name);
		}
	});
});

describe('SaveKeySetting', () => {
	it('has a named section before anything is loaded', () => {
		overwriteGetLocale(() => 'en');

		const { body } = render(SaveKeySetting);

		expect(body).toContain('id="shortcut-heading"');
		expect(body).toContain('aria-busy="true"');
	});
});
