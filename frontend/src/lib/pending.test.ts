import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PENDING_MS, PENDING_TRIES, pollPending } from '#lib/pending.js';

let visibility = 'visible';
let changed = () => {};
const read = vi.fn(async () => {});
const wait = (times: number) => vi.advanceTimersByTimeAsync(PENDING_MS * times);
function turn(state: 'visible' | 'hidden') {
	visibility = state;
	changed();
}

beforeEach(() => {
	vi.useFakeTimers();
	visibility = 'visible';
	read.mockClear();
	vi.stubGlobal('document', {
		get visibilityState() {
			return visibility;
		},
		addEventListener: (_type: string, listener: () => void) => (changed = listener),
		removeEventListener: () => (changed = () => {})
	});
});
afterEach(() => {
	vi.useRealTimers();
	vi.unstubAllGlobals();
});

describe('pollPending', () => {
	it('reads a bounded number of times', async () => {
		pollPending(read);

		await wait(PENDING_TRIES * 2);

		expect(read).toHaveBeenCalledTimes(PENDING_TRIES);
	});

	it('pauses while hidden, reads on return and ends when stopped', async () => {
		const stop = pollPending(read);

		turn('hidden');
		await wait(5);
		expect(read).not.toHaveBeenCalled();
		turn('visible');
		await wait(0);
		expect(read).toHaveBeenCalledTimes(1);
		await wait(1);
		expect(read).toHaveBeenCalledTimes(2);

		stop();
		await wait(5);
		expect(read).toHaveBeenCalledTimes(2);
	});
});
