// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { extract, MAX_BLOCKS, MAX_CHARS, toBlocks } from './extract.js';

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

describe('limits while parsing', () => {
	afterEach(() => void vi.restoreAllMocks());

	const divs = '<div>'.repeat(5_000);
	const refused = (html: string) => expect(() => extract(bytes(html))).toThrow('too_many_elements');

	// Each of these hid the tags from a reading of the source that was not the browser's.
	it.each(['<!-->', '<!--->', '<!--x--!>', '<title-x>', '<svg><style>', '<svg><title>'])(
		'counts what follows %s',
		(prefix) => refused(prefix + divs)
	);

	it('refuses formatting elements that the parser copies over and over', () => {
		const open = Array.from({ length: 300 }, (_, n) => `<b id=${n}>`).join('');

		refused(`<p>${open}</p>${'<p>x</p>'.repeat(2_000)}`);
	});

	it('refuses a tag with very many attributes', () => {
		refused(`<div ${Array.from({ length: 2_000 }, (_, n) => `a${n}`).join(' ')}>x`);
	});

	it('refuses much text deep inside', () => {
		refused(`${'<div>'.repeat(120)}<p>${'a, '.repeat(100_000)}`);
	});

	it('stops when parsing takes too long', () => {
		let now = 0;
		vi.spyOn(performance, 'now').mockImplementation(() => (now += 1_000));

		refused(`<p>${paragraph}</p>`.repeat(3));
	});

	it('keeps text whose tags and characters are split between pieces', () => {
		const text = '한글 😀 &amp; more. '.repeat(100);

		const article = extract(bytes(`<article><p class="x">${text}</p></article>`));

		expect(article.blocks).toEqual([{ kind: 'p', text: text.replaceAll('&amp;', '&').trim() }]);
	});
});

describe('long runs of spaces', () => {
	const spaces = ' '.repeat(300_000);

	it('takes linear time in <pre>', () => {
		const pre = new DOMParser().parseFromString(`<pre>a${spaces}b</pre>`, 'text/html');
		const start = performance.now();

		toBlocks(pre.body);

		expect(performance.now() - start).toBeLessThan(1_000);
	});

	it('takes linear time in attributes and the title', () => {
		const html = `<title>a${spaces}b</title><meta property="${spaces}x" content="y">
			<article><p><img srcset="${'a'.repeat(100_000)} b">${paragraph}</p></article>`;
		const start = performance.now();

		extract(bytes(html));

		expect(performance.now() - start).toBeLessThan(2_000);
	});
});
