import { describe, expect, it } from 'vitest';
import { charsetOf, decode } from './charset.js';

const ascii = (text: string) => new TextEncoder().encode(text);
// "한글" in EUC-KR. The Windows extension of browsers is not in Node's decoder.
const korean = [0xc7, 0xd1, 0xb1, 0xdb];

describe('charsetOf', () => {
	it.each(['cp949', 'MS949', 'uhc', 'x-windows-949', 'euc_kr', 'EUC-KR', 'ks_c_5601-1987'])(
		'reads %s as EUC-KR',
		(name) => {
			expect(charsetOf(new Uint8Array(korean), name)).toBe('euc-kr');
			expect(decode(new Uint8Array(korean), name)).toBe('한글');
		}
	);

	it.each([
		'<meta charset="EUC-KR">',
		"<meta charset='cp949'>",
		'<meta http-equiv="Content-Type" content="text/html; charset=ks_c_5601-1987">'
	])('takes it from %s', (meta) => {
		const bytes = new Uint8Array([...ascii(`<html><head>${meta}<title>`), ...korean]);

		expect(decode(bytes)).toContain('한글');
	});

	it('takes the header before <meta>, and UTF-8 without either', () => {
		expect(charsetOf(ascii('<meta charset="euc-kr">'), 'utf-8')).toBe('utf-8');
		expect(charsetOf(ascii('<p>x</p>'))).toBe('utf-8');
	});

	it('reads an unknown name or UTF-16 in <meta> as UTF-8', () => {
		expect(charsetOf(ascii(''), 'no-such-charset')).toBe('utf-8');
		expect(charsetOf(ascii('<meta charset="utf-16">'))).toBe('utf-8');
	});

	it('passes over a declaration in a comment', () => {
		expect(charsetOf(ascii('<!-- <meta charset="euc-kr"> --><p>x</p>'))).toBe('utf-8');
	});

	it('does not slow down on many unclosed tags', () => {
		const start = performance.now();
		charsetOf(ascii('<meta '.repeat(100_000)));

		expect(performance.now() - start).toBeLessThan(1000);
	});

	it('does not slow down on a long run of spaces in a declaration', () => {
		const start = performance.now();
		charsetOf(ascii(`<meta charset=${' '.repeat(65_000)}>`));

		expect(performance.now() - start).toBeLessThan(1000);
	});
});
