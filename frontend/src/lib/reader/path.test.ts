import { describe, expect, it } from 'vitest';
import { articleQuery } from './path.js';

describe('articleQuery', () => {
	it('names the article and the tab to go back to', () => {
		expect(articleQuery('a b', 'addresses')).toBe('?item=a%20b&tab=addresses');
		expect(articleQuery('x', 'offline')).toBe('?item=x&tab=offline');
		// From another screen.
		expect(articleQuery('x')).toBe('?item=x');
	});
});
