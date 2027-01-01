import { beforeEach, describe, expect, it, vi } from 'vitest';
import { followAccount } from '#lib/accountChange.js';
import type { Change } from '#lib/reader/store.js';

const calls: string[] = [];
let tell: (change: Change) => Promise<void>;
let answer: () => void;

vi.mock('$app/navigation', () => ({
	invalidateAll: () => new Promise<void>((resolve) => (answer = resolve))
}));
vi.mock('#lib/reader/store.js', () => ({
	watch: (listener: typeof tell) => {
		tell = listener;
		return () => calls.push('stopped');
	}
}));

const follow = () =>
	followAccount(
		() => 'a',
		() => calls.push('clear'),
		() => calls.push('reload')
	);

beforeEach(() => (calls.length = 0));

describe('followAccount', () => {
	it('clears at once for another account or nobody, and reads again only after asking', async () => {
		follow();

		await tell({});
		await tell({ account: 'a' });
		expect(calls).toEqual([]);

		const first = tell({ account: null });
		const answerFirst = answer;
		expect(calls).toEqual(['clear']);
		const second = tell({ account: 'b' });
		answerFirst();
		await first;
		// A later change is still being asked about.
		expect(calls).toEqual(['clear', 'clear']);
		answer();
		await second;
		expect(calls).toEqual(['clear', 'clear', 'reload']);
	});

	it('reads nothing for a screen that was left', async () => {
		const leave = follow();
		const change = tell({ account: null });

		leave();
		answer();
		await change;

		expect(calls).toEqual(['clear', 'stopped']);
	});
});
