import { describe, expect, it } from 'vitest';
import en from '../../../messages/en.json';
import ko from '../../../messages/ko.json';

describe('message files', () => {
	it('have the same keys in ko and en', () => {
		expect(Object.keys(ko).sort()).toEqual(Object.keys(en).sort());
	});
});
