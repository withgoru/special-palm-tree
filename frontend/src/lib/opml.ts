/** OPML files of the subscriptions, written and read in the browser (design.md section 4). */

export const MAX_FILE_BYTES = 1_000_000;
export const MAX_ENTRIES = 500;
/** MAX_URL in backend/src/core/items.py. */
const MAX_URL = 2000;
const MAX_TITLE = 200;

export interface Entry {
	url: string;
	title: string;
}

export type OpmlProblem =
	'too_large' | 'encoding' | 'doctype' | 'xml' | 'not_opml' | 'too_many' | 'empty';

export type Parsed =
	| { ok: true; entries: Entry[]; duplicates: number; unusable: number }
	| { ok: false; problem: OpmlProblem };

/** Characters that no XML 1.0 document may hold, lone surrogates included. */
const FORBIDDEN = /[^\t\n\r\u0020-\uD7FF\uE000-\uFFFD\u{10000}-\u{10FFFF}]/gu;

const ENTITIES: Record<string, string> = {
	'&': '&amp;',
	'<': '&lt;',
	'>': '&gt;',
	'"': '&quot;',
	"'": '&apos;',
	// As characters, a parser would turn these into spaces.
	'\t': '&#9;',
	'\n': '&#10;',
	'\r': '&#13;'
};

const escape = (text: string) =>
	text.replace(FORBIDDEN, '').replace(/[&<>"'\t\n\r]/g, (char) => ENTITIES[char]);

export function writeOpml(feeds: { url: string; title: string | null }[]) {
	const outlines = feeds.map(({ url, title }) => {
		const name = escape(title || url);
		return `    <outline type="rss" text="${name}" title="${name}" xmlUrl="${escape(url)}"/>`;
	});
	return [
		'<?xml version="1.0" encoding="UTF-8"?>',
		'<opml version="2.0">',
		'  <head>',
		'    <title>special-palm-tree</title>',
		'  </head>',
		'  <body>',
		...outlines,
		'  </body>',
		'</opml>',
		''
	].join('\n');
}

/**
 * The stored form of an address, close to parse_url in backend/src/adapters/http.py, so that the
 * same feed is recognised. Undefined: the server would refuse it in any case (is_allowed in
 * backend/src/core/fetch.py), and a feed must not be removed to make room for it. The server has
 * the last word.
 */
export function feedKey(address: string) {
	// eslint-disable-next-line no-control-regex
	if (!/^https?:\/\//i.test(address) || /[\\\u0000-\u001f\u007f]/.test(address)) return;
	let url: URL;
	try {
		url = new URL(address);
	} catch {
		return;
	}
	const host = url.hostname.replace(/\.+$/, '');
	const last = host.slice(host.lastIndexOf('.') + 1);
	if (url.username || url.password || !['', '80', '443'].includes(url.port)) return;
	if (!/^[a-z0-9._-]+$/.test(host) || !host.includes('.') || host.endsWith('.localhost')) return;
	if (/^([0-9]+|0x[0-9a-f]*)$/.test(last)) return;
	const quote = (text: string) =>
		text.replace(/[^A-Za-z0-9/%:@!$&'()*+,;=?[\]\-._~]/g, (char) => encodeURIComponent(char));
	const port = url.port ? `:${url.port}` : '';
	const key = `${url.protocol}//${host}${port}${quote(url.pathname)}${quote(url.search)}`;
	return key.length > MAX_URL ? undefined : key;
}

// Names for EUC-KR (with its Windows extension) that TextDecoder does not know.
const KOREAN = new Set(['cp949', 'ms949', 'uhc', 'x-windows-949', 'euc_kr']);

/** By the byte order mark, then the XML declaration, else UTF-8. */
function encodingOf(bytes: Uint8Array) {
	const [a, b, c] = bytes;
	if (a === 0xef && b === 0xbb && c === 0xbf) return 'utf-8';
	if ((a === 0xff && b === 0xfe) || (a === 0x3c && b === 0)) return 'utf-16le';
	if ((a === 0xfe && b === 0xff) || (a === 0 && b === 0x3c)) return 'utf-16be';
	const head = new TextDecoder('windows-1252').decode(bytes.subarray(0, 200));
	const declared = /^<\?xml\s[^>]*?\bencoding\s*=\s*["']([A-Za-z][A-Za-z0-9._-]*)["']/.exec(head);
	const name = declared?.[1].toLowerCase() ?? 'utf-8';
	return KOREAN.has(name) ? 'euc-kr' : name;
}

/** Whether the prolog, the only place for one, has a DOCTYPE. */
function hasDoctype(text: string) {
	let at = 0;
	for (;;) {
		while (/\s/.test(text.charAt(at))) at++;
		const close = text.startsWith('<!--', at) ? '-->' : text.startsWith('<?', at) ? '?>' : '';
		if (!close) return text.slice(at, at + 9).toUpperCase() === '<!DOCTYPE';
		const end = text.indexOf(close, at + 2);
		if (end < 0) return false;
		at = end + close.length;
	}
}

function attribute(element: Element, name: string) {
	// Other readers write xmlUrl in more than one case.
	const found = [...element.attributes].find((one) => one.name.toLowerCase() === name);
	return found?.value.trim() ?? '';
}

/** The feeds of a file, in document order, from folders of any depth. */
export function readOpml(bytes: Uint8Array): Parsed {
	const problem = (problem: OpmlProblem): Parsed => ({ ok: false, problem });
	if (bytes.length > MAX_FILE_BYTES) return problem('too_large');
	let text: string;
	try {
		text = new TextDecoder(encodingOf(bytes), { fatal: true }).decode(bytes);
	} catch {
		return problem('encoding');
	}
	// Before parsing: no entity is ever defined.
	if (hasDoctype(text)) return problem('doctype');
	let document: Document;
	try {
		document = new DOMParser().parseFromString(text, 'application/xml');
	} catch {
		return problem('xml');
	}
	if (document.getElementsByTagNameNS('*', 'parsererror').length > 0) return problem('xml');
	if (document.documentElement.localName !== 'opml') return problem('not_opml');

	const entries: Entry[] = [];
	const seen = new Set<string>();
	let found = 0;
	let duplicates = 0;
	let unusable = 0;
	for (const outline of document.getElementsByTagName('outline')) {
		const url = attribute(outline, 'xmlurl');
		// Without an address it is a folder, or not a feed.
		if (!url) continue;
		if (++found > MAX_ENTRIES) return problem('too_many');
		const key = feedKey(url);
		if (key === undefined) unusable++;
		else if (seen.has(key)) duplicates++;
		else {
			seen.add(key);
			const title = attribute(outline, 'title') || attribute(outline, 'text');
			entries.push({ url, title: title.slice(0, MAX_TITLE) });
		}
	}
	if (found === 0) return problem('empty');
	return { ok: true, entries, duplicates, unusable };
}
