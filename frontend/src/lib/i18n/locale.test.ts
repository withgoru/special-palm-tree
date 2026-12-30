import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getLocale } from '#lib/paraglide/runtime.js';
import { browserLocale, pickedLocale, pickLocale, setAccountLocale } from './locale';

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

describe('screen language', () => {
	beforeEach(() => {
		const store = new Map<string, string>();
		vi.stubGlobal('window', {});
		vi.stubGlobal('navigator', { languages: ['ko-KR'] });
		vi.stubGlobal('localStorage', {
			getItem: (key: string) => store.get(key) ?? null,
			setItem: (key: string, value: string) => store.set(key, value)
		});
		setAccountLocale(undefined);
	});
	afterEach(() => vi.unstubAllGlobals());

	it('follows the browser without storing it as a choice', () => {
		expect(getLocale()).toBe('ko');
		expect(pickedLocale()).toBeUndefined();
	});

	it('prefers the account over the browser', () => {
		getLocale();
		setAccountLocale('en');

		expect(getLocale()).toBe('en');
	});

	it('prefers a choice over the account', () => {
		setAccountLocale('en');
		pickLocale('ko');

		expect(getLocale()).toBe('ko');
		expect(pickedLocale()).toBe('ko');
	});

	it('ignores an unknown stored value', () => {
		localStorage.setItem('locale', 'fr');

		expect(pickedLocale()).toBeUndefined();
	});
});
