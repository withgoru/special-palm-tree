// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';
import { feedKey, MAX_ENTRIES, MAX_FILE_BYTES, readOpml, writeOpml } from './opml';

const bytes = (text: string) => new TextEncoder().encode(text);
const doc = (body: string, head = '') => `${head}<opml version="2.0"><body>${body}</body></opml>`;
const feed = (url: string, title = 't') => `<outline title="${title}" xmlUrl="${url}"/>`;
const read = (text: string) => readOpml(bytes(text));

describe('writeOpml and readOpml', () => {
	it('give the same list back, with XML escaped and forbidden characters removed', () => {
		const feeds = [
			{ url: 'https://a.example.com/f?x=1&y=%22', title: `<A> & "B" 'C'\n\tD` },
			{ url: 'https://b.example.com/feed', title: null },
			{ url: 'http://xn--bj0bj06e.example.com/', title: '한글 😀\u0000\u000b\ud800\uffff' }
		];

		const result = readOpml(bytes(writeOpml(feeds)));

		expect(result).toEqual({
			ok: true,
			duplicates: 0,
			unusable: 0,
			entries: [
				{ url: feeds[0].url, title: `<A> & "B" 'C'\n\tD` },
				{ url: feeds[1].url, title: feeds[1].url },
				{ url: feeds[2].url, title: '한글 😀' }
			]
		});
	});
});

describe('readOpml', () => {
	it('reads nested folders and either case of xmlUrl', () => {
		const result = read(
			doc(
				`<outline text="a"><outline text="b"><outline text="B" xmlurl="https://a.example.com/"/>` +
					`</outline></outline><outline text="folder"/>`
			)
		);

		expect(result).toMatchObject({
			entries: [{ url: 'https://a.example.com/', title: 'B' }]
		});
	});

	it('counts duplicates and addresses that cannot be added', () => {
		const result = read(
			doc(
				feed('https://A.example.com') +
					feed('https://a.example.com:443/#top') +
					feed('feed://a.example.com/') +
					feed('javascript:alert(1)') +
					feed('/relative') +
					feed('https://localhost/') +
					feed('http://127.1/') +
					feed('https://user:pw@a.example.com/') +
					feed('https://a.example.com:8080/')
			)
		);

		expect(result).toMatchObject({ ok: true, duplicates: 1, unusable: 7 });
		expect(result.ok && result.entries).toHaveLength(1);
	});

	it.each([
		['doctype', `<?xml version="1.0"?><!-- c --><!DOCTYPE opml [<!ENTITY a "b">]>${doc('')}`],
		['xml', '<opml><body></opml>'],
		['xml', doc('<outline xmlUrl="https://a.example.com/?a&b"/>')],
		['not_opml', '<rss></rss>'],
		['empty', doc('<outline text="folder"/>')],
		['too_many', doc(feed('https://a.example.com/').repeat(MAX_ENTRIES + 1))],
		['too_large', ' '.repeat(MAX_FILE_BYTES + 1)],
		['encoding', doc('', '<?xml version="1.0" encoding="nope"?>')]
	])('refuses with %s', (problem, text) => {
		expect(read(text)).toEqual({ ok: false, problem });
	});

	it('does not take a DOCTYPE inside a comment for one', () => {
		expect(read(doc(feed('https://a.example.com/'), '<!-- <!DOCTYPE x> -->')).ok).toBe(true);
	});

	it('reads EUC-KR and UTF-16, and refuses broken UTF-8', () => {
		const [before, after] = doc(
			feed('https://a.example.com/', '|'),
			'<?xml version="1.0" encoding="EUC-KR"?>'
		).split('|');
		// "한" in EUC-KR.
		const korean = new Uint8Array([...bytes(before), 0xc7, 0xd1, ...bytes(after)]);
		const text = `\ufeff${doc(feed('https://a.example.com/', '한'))}`;
		const wide = new Uint8Array(text.length * 2);
		for (let i = 0; i < text.length; i++) {
			new DataView(wide.buffer).setUint16(i * 2, text.charCodeAt(i), true);
		}

		expect(readOpml(korean)).toMatchObject({ entries: [{ title: '한' }] });
		expect(readOpml(wide)).toMatchObject({ entries: [{ title: '한' }] });
		expect(readOpml(new Uint8Array([...bytes(doc('')), 0xff]))).toEqual({
			ok: false,
			problem: 'encoding'
		});
	});
});

describe('feedKey', () => {
	it('matches the stored form of the server', () => {
		expect(feedKey('HTTPS://Example.COM./a b?q="1"')).toBe('https://example.com/a%20b?q=%221%22');
		expect(feedKey('http://한글.example.com')).toBe('http://xn--bj0bj06e.example.com/');
		expect(feedKey(`https://a.example.com/${'a'.repeat(2000)}`)).toBeUndefined();
	});
});
