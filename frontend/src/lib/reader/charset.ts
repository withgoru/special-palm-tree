/** Which encoding the bytes of a page are in: the header, then <meta>, then UTF-8. */

// Names that sites use for EUC-KR (with its Windows extension, which TextDecoder includes).
const KOREAN = new Set(['cp949', 'ms949', 'uhc', 'x-windows-949', 'euc_kr']);
// A declaration further down is not looked for.
const HEAD_BYTES = 65_536;

/** The name TextDecoder takes. An unknown one is UTF-8. */
function known(name: string) {
	const lower = name.toLowerCase();
	const label = KOREAN.has(lower) ? 'euc-kr' : lower;
	try {
		return new TextDecoder(label).encoding;
	} catch {
		return 'utf-8';
	}
}

/** The charset of the first <meta> that declares one, else undefined. */
function declared(bytes: Uint8Array) {
	// One byte, one character: the declaration itself is ASCII.
	const head = new TextDecoder('windows-1252')
		.decode(bytes.subarray(0, HEAD_BYTES))
		.replace(/<!--[\s\S]*?(-->|$)/g, '');
	// [^<>]: a tag that is never closed is not searched again from every "<meta".
	for (const [tag] of head.matchAll(/<meta\b[^<>]*>/gi)) {
		const name = /\bcharset\s*=\s*(?:["']\s*)?([A-Za-z0-9_:-]{1,40})/i.exec(tag)?.[1];
		// A document whose <meta> could be read as ASCII is not UTF-16.
		if (name) return /^utf-?16/i.test(name) ? 'utf-8' : name;
	}
}

export function charsetOf(bytes: Uint8Array, header?: string) {
	return known(header || declared(bytes) || 'utf-8');
}

export function decode(bytes: Uint8Array, header?: string) {
	return new TextDecoder(charsetOf(bytes, header)).decode(bytes);
}
