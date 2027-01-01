import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, test, vi } from 'vitest';
import CopyButton from './CopyButton.svelte';

let shown: object | undefined;
afterEach(() => {
	if (shown) void unmount(shown);
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
});

async function press(writeText: (text: string) => Promise<void>) {
	vi.stubGlobal('navigator', { clipboard: { writeText } });
	shown = mount(CopyButton, { target: document.body, props: { text: 'abc', label: 'Copy' } });
	flushSync();
	document.querySelector('button')?.click();
	await new Promise((done) => setTimeout(done));
	flushSync();
	return document.querySelector('[role="status"]')?.textContent?.trim();
}

test('says beside the button that the text was copied', async () => {
	const writeText = vi.fn(async () => {});
	expect(await press(writeText)).toContain('Copied');
	expect(writeText).toHaveBeenCalledWith('abc');
});

test('says that copying failed', async () => {
	expect(await press(() => Promise.reject(new Error('denied')))).toContain('Could not copy');
});
