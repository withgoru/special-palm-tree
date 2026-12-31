/** "Keep in Reader": the page of a post through the server, its text onto this device. */

import { m } from '#lib/paraglide/messages.js';
import { fetchPage } from './page.js';
import { keptArticles, MAX_ARTICLES, saveArticle, type Saved } from './store.js';

export interface Post {
	id: number;
	url: string;
	title: string;
	/** The name of the feed, or ''. */
	source: string;
}

export type Kept = { ok: true; id: string } | { ok: false; error: string };

export async function keep(fetcher: typeof fetch, account: string, post: Post): Promise<Kept> {
	try {
		// Before the fetch, which counts against a limit of the server.
		const kept = await keptArticles(account);
		if (!kept.has(post.url) && kept.size >= MAX_ARTICLES) return { ok: false, error: 'full' };
		const page = await fetchPage(fetcher, post.id);
		if (!page.ok) return page;
		// Loaded only here: it carries Readability.
		const { extract, ExtractError } = await import('./extract.js');
		let article;
		try {
			article = extract(page.bytes, page.charset);
		} catch (error) {
			if (error instanceof ExtractError) return { ok: false, error: error.code };
			throw error;
		}
		let saved: Saved;
		try {
			saved = await saveArticle(account, post.url, {
				...article,
				title: post.title || article.title,
				source: post.source
			});
		} catch {
			return { ok: false, error: 'storage' };
		}
		if (saved.ok) {
			// Asks the browser not to clear it when space runs low. It may refuse.
			void globalThis.navigator?.storage?.persist?.().catch(() => {});
		}
		return saved;
	} catch {
		return { ok: false, error: '' };
	}
}

const problems: Record<string, () => string> = {
	full: m.reader_error_full,
	storage: m.reader_error_storage,
	signed_out: m.reader_error_signed_out,
	reader_busy: m.reader_error_busy,
	rate_limited: m.reader_error_rate,
	// The site refuses the server. There is no way around it, and none is tried.
	http_401: m.reader_error_refused,
	http_403: m.reader_error_refused,
	http_451: m.reader_error_refused,
	not_html: m.reader_error_unreadable,
	not_readable: m.reader_error_unreadable,
	too_many_elements: m.reader_error_unreadable,
	too_large: m.reader_error_large,
	'': m.error_failed
};

/** The text for why a post was not kept. Codes themselves are never shown. */
export function keepProblem(code: string) {
	return Object.hasOwn(problems, code) ? problems[code]() : m.reader_error_fetch();
}
