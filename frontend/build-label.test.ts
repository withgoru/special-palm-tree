import { expect, test } from 'vitest';
import { buildLabel } from './build-label.ts';

test('names the pull request of a squash merge', () => {
	expect(buildLabel(() => 'abc1234\nfeat: add a thing (#99)\n')).toBe('#99');
});

test('falls back to the commit', () => {
	expect(buildLabel(() => 'abc1234\nMerge branch main\n')).toBe('abc1234');
});

test('is empty without git', () => {
	expect(
		buildLabel(() => {
			throw new Error('no git');
		})
	).toBe('');
});
