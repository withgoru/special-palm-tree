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
			// Not /\s+$/, which takes quadratic time on a long run of spaces before other text.
			add(kind, text.replace(/^\n+/, '').trimEnd());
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

// Characters times their depth: Readability reads the text again for each element around it.
const MAX_TEXT_DEPTH = 30_000_000;
const MAX_PARSE_MS = 1_500;
// Small, so that what one piece of the source can do before the next check is bounded.
const CHUNK = 256;
// The depths are added up again after this many new elements.
const DEPTH_STEP = 250;
const MAX_ATTRIBUTES = 1_000;
const MAX_VALUE = 1_000;

/** Whether the depths of all elements add up to more than MAX_DEPTH_SUM. */
function tooDeep(root: Element) {
	let depths = 0;
	let depth = 0;
	let element: Element | null = root;
	// In document order, without recursion.
	while (element && depths <= MAX_DEPTH_SUM) {
		depths += depth;
		if (element.firstElementChild) {
			element = element.firstElementChild;
			depth++;
			continue;
		}
		while (element && element !== root && !element.nextElementSibling) {
			element = element.parentElement;
			depth--;
		}
		element = element === root ? null : (element?.nextElementSibling ?? null);
	}
	return depths > MAX_DEPTH_SUM;
}

/**
 * The source as a document that runs no script and loads nothing, like one of DOMParser. It is
 * written piece by piece, so that the browser's own parser can be stopped: once the document has
 * too many or too deeply nested elements, or takes too long. Looking at the source beforehand
 * would need a second parser that reads it exactly as this one does.
 */
function parseHtml(html: string) {
	const parsed = document.implementation.createHTMLDocument('');
	parsed.open();
	const elements = parsed.getElementsByTagName('*');
	const start = performance.now();
	let checked = 0;
	for (let at = 0; at < html.length; at += CHUNK) {
		parsed.write(html.slice(at, at + CHUNK));
		let deep = false;
		if (elements.length - checked >= DEPTH_STEP) {
			checked = elements.length;
			deep = tooDeep(parsed.documentElement);
		}
		if (deep || elements.length > MAX_ELEMENTS || performance.now() - start > MAX_PARSE_MS) {
			throw new ExtractError('too_many_elements');
		}
	}
	parsed.close();
	if (elements.length > MAX_ELEMENTS || tooDeep(parsed.documentElement)) {
		throw new ExtractError('too_many_elements');
	}
	return parsed;
}

/**
 * Bounds what Readability reads with patterns and copies one by one: some of them take quadratic
 * time on a long value.
 */
function shorten(parsed: Document) {
	let work = 0;
	for (const element of parsed.getElementsByTagName('*')) {
		if (element.attributes.length > MAX_ATTRIBUTES) {
			throw new ExtractError('too_many_elements');
		}
		for (const attribute of element.attributes) {
			if (attribute.value.length > MAX_VALUE) {
				attribute.value = attribute.value.slice(0, MAX_VALUE);
			}
		}
		let chars = 0;
		for (const child of element.childNodes) {
			if (child.nodeType === 3) chars += child.nodeValue!.length;
		}
		for (let up: Element | null = element; chars && up; up = up.parentElement) work += chars;
		if (work > MAX_TEXT_DEPTH) throw new ExtractError('too_many_elements');
		if (element.localName === 'title' && (element.textContent?.length ?? 0) > MAX_VALUE) {
			element.textContent = element.textContent!.slice(0, MAX_VALUE);
		}
	}
}

export function extract(bytes: Uint8Array, charset?: string): Article {
	const parsed = parseHtml(decode(bytes, charset));
	shorten(parsed);
	// The element itself instead of its HTML. JSON-LD is not needed for the title and the text.
	const result = new Readability<Node>(parsed, {
		serializer: (node) => node,
		disableJSONLD: true
	}).parse();
	if (!result?.content) throw new ExtractError('not_readable');
	const { blocks, truncated } = toBlocks(result.content);
	if (blocks.length === 0) throw new ExtractError('not_readable');
	const title = (result.title ?? '').replace(/\s+/g, ' ').trim().slice(0, MAX_TITLE);
	return { title, blocks, truncated };
}
