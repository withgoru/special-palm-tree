// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { extract, MAX_BLOCKS, MAX_CHARS, toBlocks, tooComplex } from './extract.js';

const bytes = (text: string) => new TextEncoder().encode(text);
const blocksOf = (html: string) =>
	toBlocks(new DOMParser().parseFromString(html, 'text/html').body);
const paragraph = 'The quick brown fox jumps over the lazy dog, again and again. '.repeat(5);

describe('toBlocks', () => {
	it('gives each block its kind, and only text', () => {
		const { blocks } = blocksOf(`
			<h2>Head <em>line</em></h2>
			<div>one<br>two<br><br>three</div>
			<ul><li><p>first</p></li><li>second</li></ul>
			<blockquote><p>said</p></blockquote>
			<pre>a  b\n  c<br>d</pre>
			<table><tr><td>x</td><td>y</td></tr></table>
			<script>bad()</script><style>p {}</style><img alt="no">`);

		expect(blocks).toEqual([
			{ kind: 'h', text: 'Head line' },
			{ kind: 'p', text: 'one\ntwo' },
			{ kind: 'p', text: 'three' },
			{ kind: 'li', text: 'first' },
			{ kind: 'li', text: 'second' },
			{ kind: 'quote', text: 'said' },
			{ kind: 'pre', text: 'a  b\n  c\nd' },
			{ kind: 'p', text: 'x y' }
		]);
	});

	it('cuts at the number of characters and of blocks', () => {
		const long = blocksOf(`<p>${'a'.repeat(MAX_CHARS - 1)}</p><p>😀</p><p>b</p>`);
		const many = blocksOf('<p>a</p>'.repeat(MAX_BLOCKS + 1));

		expect(long.truncated).toBe(true);
		expect(long.blocks.map((block) => block.text.length)).toEqual([MAX_CHARS - 1]);
		expect(many.truncated).toBe(true);
		expect(many.blocks).toHaveLength(MAX_BLOCKS);
	});
});

describe('extract', () => {
	it('keeps the article and no markup', () => {
		const html = `<title>A title</title><nav><a href="/">Home</a></nav><article>
			<p>${paragraph}</p><p>${paragraph}<img src=x onerror="bad()"></p>
			<script>bad()</script><p>&lt;script&gt; is text here. ${paragraph}</p></article>`;

		const article = extract(bytes(html));

		expect(article.title).toBe('A title');
		expect(article.blocks).toHaveLength(3);
		expect(article.blocks[2].text).toContain('<script> is text here.');
		expect(JSON.stringify(article)).not.toContain('bad()');
	});

	it('refuses a page without text, or with too many or too deep elements', () => {
		expect(() => extract(bytes(`${'<div>'.repeat(450)}${'<p>x</p>'.repeat(2_000)}`))).toThrow(
			'too_many_elements'
		);
		expect(() => extract(bytes('<div></div>'))).toThrow('not_readable');
		expect(() => extract(bytes('<p>x</p>'.repeat(20_001)))).toThrow('too_many_elements');
	});
});

describe('tooComplex', () => {
	it('refuses what would stall the parser', () => {
		const open = Array.from({ length: 300 }, (_, n) => `<b id=${n}>`).join('');

		expect(tooComplex(`${open}${'<p>x'.repeat(400)}`)).toBe(true);
		expect(tooComplex('<i>'.repeat(30_001))).toBe(true);
		// Few enough open elements, but copied into many paragraphs.
		const some = Array.from({ length: 100 }, (_, n) => `<b id=${n}>`).join('');
		expect(tooComplex(`<p>${some}</p>${'<p>x</p>'.repeat(2_000)}`)).toBe(true);
	});

	it('refuses deep nesting and a tag with very many attributes', () => {
		const names = Array.from({ length: 2_000 }, (_, n) => `a${n}`).join(' ');

		expect(tooComplex('<div>'.repeat(501))).toBe(true);
		expect(tooComplex(`<div ${names}>`)).toBe(true);
		expect(tooComplex(`<img src="data:,${'a '.repeat(5_000)}">`)).toBe(false);
	});

	it('lets ordinary pages through', () => {
		expect(tooComplex('<svg><path d="M0"/></svg><p><li><br>'.repeat(2_000))).toBe(false);
		expect(tooComplex('<p><a href="a>b">x</a></p>'.repeat(5_000))).toBe(false);
		expect(tooComplex(`<script>${'"<b>"'.repeat(1_000)}</script><!-- <b> -->`)).toBe(false);
	});
});
