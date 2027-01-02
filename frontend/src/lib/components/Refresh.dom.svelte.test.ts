import { flushSync, mount, unmount } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Refresh from './Refresh.svelte';

const settle = () => new Promise((done) => setTimeout(done));
const onrefresh = vi.fn<() => Promise<boolean>>();
let component: object;

afterEach(async () => {
	await unmount(component);
	document.body.innerHTML = '';
	Reflect.deleteProperty(navigator, 'standalone');
	vi.clearAllMocks();
});

function show(standalone: boolean | undefined, paused = false) {
	Object.defineProperty(navigator, 'standalone', { value: standalone, configurable: true });
	onrefresh.mockResolvedValue(true);
	component = mount(Refresh, { target: document.body, props: { onrefresh, paused } });
	flushSync();
}

function touch(type: string, points: [number, number][], target: Element = document.body) {
	const event = new Event(type, { bubbles: true });
	Object.defineProperty(event, 'touches', {
		value: points.map(([clientX, clientY]) => ({ clientX, clientY }))
	});
	target.dispatchEvent(event);
	flushSync();
}

function drag(to: [number, number], target?: Element) {
	touch('touchstart', [[100, 100]], target);
	touch('touchmove', [to], target);
	touch('touchend', [], target);
}

describe('Refresh', () => {
	it.each([false, undefined])('adds nothing in a browser (standalone %s)', (standalone) => {
		show(standalone);

		drag([100, 300]);

		expect(document.body.textContent?.trim()).toBe('');
		expect(onrefresh).not.toHaveBeenCalled();
	});

	it('refreshes on a long enough pull, saying what letting go will do', async () => {
		show(true);

		touch('touchstart', [[100, 100]]);
		touch('touchmove', [[100, 150]]);
		expect(document.body.textContent).toContain('Pull to refresh');
		touch('touchmove', [[105, 190]]);
		expect(document.body.textContent).toContain('Release to refresh');
		touch('touchend', []);
		await settle();

		expect(onrefresh).toHaveBeenCalledOnce();
	});

	it.each([
		['a short pull', [100, 160]],
		['a sideways swipe', [300, 190]],
		['a push up', [100, 20]]
	] as const)('ignores %s', (_, to) => {
		show(true);

		drag([...to]);

		expect(onrefresh).not.toHaveBeenCalled();
	});

	it('ignores a pull further down the page, in a field or with two fingers', () => {
		show(true);
		const field = document.body.appendChild(document.createElement('input'));

		drag([100, 300], field);
		vi.stubGlobal('scrollY', 40);
		drag([100, 300]);
		vi.unstubAllGlobals();
		touch('touchstart', [
			[100, 100],
			[200, 100]
		]);
		touch('touchmove', [[100, 300]]);
		touch('touchend', []);

		expect(onrefresh).not.toHaveBeenCalled();
	});

	it('does the same from the button, once at a time, and says when it failed', async () => {
		show(true);
		let answer!: (ok: boolean) => void;
		onrefresh.mockReturnValue(new Promise((done) => (answer = done)));
		const button = document.querySelector('button')!;

		button.click();
		button.click();
		flushSync();
		expect(onrefresh).toHaveBeenCalledOnce();
		expect(document.body.textContent).toContain('Refreshing.');

		answer(false);
		await settle();
		flushSync();

		expect(document.body.textContent).toContain('Could not refresh.');
	});

	it('rests while a dialog or an editor is open', async () => {
		show(true, true);

		drag([100, 300]);
		document.querySelector('button')!.click();
		await settle();

		expect(onrefresh).not.toHaveBeenCalled();
		expect(document.querySelector('button')!.getAttribute('aria-disabled')).toBe('true');
	});

	it('ignores a pull on a zoomed page', () => {
		show(true);
		vi.stubGlobal('visualViewport', { scale: 2 });

		drag([100, 300]);
		vi.unstubAllGlobals();

		expect(onrefresh).not.toHaveBeenCalled();
	});

	it('says what letting go will do after a failure too, which goes away by itself', async () => {
		vi.useFakeTimers();
		show(true);
		onrefresh.mockResolvedValue(false);
		document.querySelector('button')!.click();
		await vi.advanceTimersByTimeAsync(0);
		flushSync();
		expect(document.body.textContent).toContain('Could not refresh.');

		touch('touchstart', [[100, 100]]);
		touch('touchmove', [[100, 190]]);
		expect(document.body.textContent).toContain('Release to refresh');
		touch('touchcancel', []);
		await vi.advanceTimersByTimeAsync(4000);
		flushSync();

		expect(document.body.textContent).not.toContain('Could not refresh.');
		vi.useRealTimers();
	});
});
