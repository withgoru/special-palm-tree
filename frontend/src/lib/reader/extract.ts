/**
 * The text of a page, extracted in the browser (design.md 4, "Reader").
 *
 * The page is someone else's HTML. It is parsed into a document of its own, which runs no script
 * and loads nothing, and only strings come out of it: no node of it reaches the screen.
 * Import this module only when it is needed: it carries Readability.
 */

import { Readability } from '@mozilla/readability';
import { decode } from './charset.js';

export const MAX_ELEMENTS = 20_000;
// Elements times their depth: what Readability's time grows with. Pages are well below a half.
const MAX_DEPTH_SUM = 500_000;
export const MAX_CHARS = 200_000;
export const MAX_BLOCKS = 2_000;
const MAX_TITLE = 500;

export interface Block {
	kind: 'p' | 'h' | 'li' | 'quote' | 'pre';
	text: string;
}

export interface Article {
	title: string;
	blocks: Block[];
	/** Cut at MAX_CHARS or MAX_BLOCKS. */
	truncated: boolean;
}

export class ExtractError extends Error {
	constructor(readonly code: 'too_many_elements' | 'not_readable') {
		super(code);
	}
}

// Without text of their own to read.
const SKIPPED = new Set(
	'audio button canvas embed iframe img input noscript object script select style svg template textarea video'.split(
		' '
	)
);
// Their text does not run on with what surrounds them.
const BLOCKS = new Set(
	'address article aside body caption dd details dialog div dl dt fieldset figcaption figure footer form header hr main nav ol p section summary table tbody tfoot thead tr ul'.split(
		' '
	)
);

function kindOf(tag: string): Block['kind'] | undefined {
	if (/^h[1-6]$/.test(tag)) return 'h';
	if (tag === 'li') return 'li';
	if (tag === 'blockquote') return 'quote';
	if (tag === 'pre') return 'pre';
}

/** The text under root as blocks. */
export function toBlocks(root: Node) {
	const blocks: Block[] = [];
	let chars = 0;
	let truncated = false;
	let buffer = '';

	const add = (kind: Block['kind'], text: string) => {
		if (!text) return;
		if (blocks.length === MAX_BLOCKS || chars === MAX_CHARS) {
			truncated = true;
			return;
		}
		if (text.length > MAX_CHARS - chars) {
			// Not between the halves of a surrogate pair.
			text = text.slice(0, MAX_CHARS - chars).replace(/[\uD800-\uDBFF]$/, '');
			truncated = true;
			chars = MAX_CHARS;
		} else chars += text.length;
		if (text) blocks.push({ kind, text });
	};

	const flush = (kind: Block['kind']) => {
		const text = buffer;
		buffer = '';
		if (kind === 'pre') {
			add(kind, text.replace(/^\n+|\s+$/g, ''));
			return;
		}
		// A newline stands for <br>: two in a row end a paragraph, one stays.
		for (const part of text.split(/\n\s*\n/)) {
			add(
				kind,
				part
					.replace(/[^\S\n]+/g, ' ')
					.replace(/ ?\n ?/g, '\n')
					.trim()
			);
		}
	};

	const walk = (node: Node, kind: Block['kind']) => {
		for (const child of node.childNodes) {
			if (child.nodeType === 3) {
				const text = child.nodeValue ?? '';
				// Line breaks of the source are spaces, except in <pre>.
				buffer += kind === 'pre' ? text : text.replace(/\s+/g, ' ');
				continue;
			}
			if (child.nodeType !== 1) continue;
			const tag = child.nodeName.toLowerCase();
			if (SKIPPED.has(tag)) continue;
			if (tag === 'br') {
				buffer += '\n';
				continue;
			}
			const own = kindOf(tag);
			// A paragraph in a list item or a quote is of its kind.
			const inner = own ?? kind;
			const isBlock = own !== undefined || BLOCKS.has(tag);
			if (kind === 'pre') {
				walk(child, kind);
				if (isBlock && !buffer.endsWith('\n')) buffer += '\n';
				continue;
			}
			if (isBlock) flush(kind);
			walk(child, inner);
			if (isBlock) flush(inner);
			// Cells of one row stay apart.
			else if (tag === 'td' || tag === 'th') buffer += ' ';
		}
	};

	walk(root, 'p');
	flush('p');
	return { blocks, truncated };
}

// Elements that the parser reopens in every paragraph until they are closed.
const REOPENED = new Set('a b big code em font i nobr s small strike strong tt u'.split(' '));
// Elements that stay open for no other: they have no content, or the next one closes them.
const NOT_NESTING = new Set(
	'area base body br caption col colgroup dd dt embed head hr html img input li link meta optgroup option p param rp rt source tbody td tfoot th thead tr track wbr'.split(
		' '
	)
);
const MAX_TAGS = 30_000;
const MAX_NESTED = 500;
const MAX_COPIES = 100_000;
const MAX_ATTRIBUTES = 1_000;

/** Whether one tag has more attributes than the parser handles quickly. */
function manyAttributes(tag: string) {
	// No shorter tag can hold that many.
	if (tag.length < 2 * MAX_ATTRIBUTES) return false;
	return tag.replace(/"[^"]*"|'[^']*'/g, '""').split(/[\s/]+/).length > MAX_ATTRIBUTES;
}

/**
 * Whether the source would keep the parser busy for too long. Parsing cannot be stopped, so this
 * looks at the text before it, roughly: at the number of tags and of the attributes of one, at how
 * deeply elements are left open, and at open formatting elements, which the parser copies into each
 * following paragraph (a small page then becomes millions of nodes).
 */
export function tooComplex(html: string) {
	let tags = 0;
	let nested = 0;
	let formatting = 0;
	let copies = 0;
	const open = new Map<string, number>();
	// Comments and the text of scripts and styles hold no tags. Attribute values may hold ">".
	const token =
		/<!--[\s\S]*?(?:-->|$)|<(script|style|textarea|title)\b[\s\S]*?(?:<\/\1\s*>|$)|<(\/?)([a-z][^\s/>]*)(?:"[^"]*"|'[^']*'|[^"'>])*/gi;
	for (const match of html.matchAll(token)) {
		const [source, , slash, name] = match;
		if (!name) continue;
		if (!slash && (++tags > MAX_TAGS || manyAttributes(source))) return true;
		const tag = name.toLowerCase();
		if (!REOPENED.has(tag)) {
			// At worst, this tag makes the parser copy every element that is still open.
			copies += formatting;
			if (copies > MAX_COPIES) return true;
		}
		// "<path />" of an icon leaves nothing open.
		if (NOT_NESTING.has(tag) || source.endsWith('/')) continue;
		const count = open.get(tag) ?? 0;
		if (!slash) {
			open.set(tag, count + 1);
			if (REOPENED.has(tag)) formatting++;
			if (++nested > MAX_NESTED) return true;
		} else if (count > 0) {
			open.set(tag, count - 1);
			if (REOPENED.has(tag)) formatting--;
			nested--;
		}
	}
	return false;
}

/** Whether the document has too many elements, or nests them too deeply. */
function tooLarge(document: Document) {
	const elements = document.getElementsByTagName('*');
	if (elements.length > MAX_ELEMENTS) return true;
	let depths = 0;
	for (const element of elements) {
		for (let up = element.parentElement; up; up = up.parentElement) depths++;
		if (depths > MAX_DEPTH_SUM) return true;
	}
	return false;
}

const parseHtml = (html: string) => new DOMParser().parseFromString(html, 'text/html');

export function extract(bytes: Uint8Array, charset?: string, parse = parseHtml): Article {
	const html = decode(bytes, charset);
	if (tooComplex(html)) throw new ExtractError('too_many_elements');
	const document = parse(html);
	if (tooLarge(document)) throw new ExtractError('too_many_elements');
	// The element itself instead of its HTML.
	const result = new Readability<Node>(document, { serializer: (node) => node }).parse();
	if (!result?.content) throw new ExtractError('not_readable');
	const { blocks, truncated } = toBlocks(result.content);
	if (blocks.length === 0) throw new ExtractError('not_readable');
	const title = (result.title ?? '').replace(/\s+/g, ' ').trim().slice(0, MAX_TITLE);
	return { title, blocks, truncated };
}
