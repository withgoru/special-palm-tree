import { describe, expect, it } from 'vitest';
import { browserLocale } from './locale';

describe('browserLocale', () => {
	it.each([
		[['ko-KR', 'en-US'], 'ko'],
		[['ko'], 'ko'],
		[['en-US', 'ko-KR'], 'en'],
		[['ja-JP'], 'en'],
		[[], 'en']
	])('maps %j to %s', (languages, expected) => {
		expect(browserLocale(languages)).toBe(expected);
	});
});
