/** Adds the chosen feeds, removing chosen subscriptions only as room is needed (design.md 4). */

import { addFeed, type Feed, listFeeds, removeFeed } from '#lib/feeds.js';
import { type Entry, feedKey } from '#lib/opml.js';

type Fetch = typeof fetch;

export interface Addition {
	entry: Entry;
	/** unknown: no answer, and the list could not be read either. */
	state: 'waiting' | 'added' | 'already' | 'failed' | 'untried' | 'unknown';
	/** The error code of a failure, '' without an answer. */
	error?: string;
}

export interface Removal {
	feed: Feed;
	/** gone: it was not subscribed any more. kept: nothing needed its place. */
	state: 'waiting' | 'removed' | 'gone' | 'failed' | 'kept' | 'unknown';
	error?: string;
}

/** Why the run ended before every chosen feed was tried. */
export type Stop =
	| 'stopped'
	| 'full'
	| 'offline'
	| 'unauthorized'
	| 'rate_limited'
	| 'feed_limit_user'
	| 'feed_limit_total';

const STOPPING = ['unauthorized', 'rate_limited', 'feed_limit_user', 'feed_limit_total'];

export interface Run {
	fetcher: Fetch;
	/** MAX_FEEDS_PER_USER. */
	limit: number;
	/** Their states are changed as the run goes. */
	additions: Addition[];
	removals: Removal[];
	/** Asked before each feed, never between a removal and its addition. */
	stopped: () => boolean;
	onchange?: () => void;
	onadded?: () => void;
	onremoved?: () => void;
}

/** One request at a time. Returns why it stopped, or undefined. */
export async function runImport(run: Run): Promise<Stop | undefined> {
	const { fetcher, limit, additions, removals } = run;
	let feeds: Feed[] = [];
	const change = () => run.onchange?.();

	async function read(): Promise<Stop | undefined> {
		const result = await listFeeds(fetcher);
		if (!result.ok) return result.error === 'unauthorized' ? 'unauthorized' : 'offline';
		feeds = result.data.feeds;
	}

	const keys = () => new Set(feeds.map((feed) => feedKey(feed.url) ?? feed.url));
	const subscribed = (entry: Entry) => keys().has(feedKey(entry.url) ?? entry.url);

	async function remove(removal: Removal): Promise<Stop | undefined> {
		const { id } = removal.feed;
		if (!feeds.some((feed) => feed.id === id)) {
			removal.state = 'gone';
			return;
		}
		const result = await removeFeed(fetcher, id);
		if (result.ok) {
			removal.state = 'removed';
			feeds = feeds.filter((feed) => feed.id !== id);
			run.onremoved?.();
		} else if (result.error === 'not_found') {
			removal.state = 'gone';
			return read();
		} else if (result.error === '') {
			// The answer was lost: the list says what happened.
			const stop = await read();
			if (stop) {
				removal.state = 'unknown';
				return stop;
			}
			removal.state = feeds.some((feed) => feed.id === id) ? 'failed' : 'removed';
			removal.error = '';
		} else {
			removal.state = 'failed';
			removal.error = result.error;
			if (STOPPING.includes(result.error)) return result.error as Stop;
		}
	}

	async function add(addition: Addition): Promise<Stop | undefined> {
		const { entry } = addition;
		const before = keys();
		const result = await addFeed(fetcher, entry.url);
		if (result.ok) {
			addition.state = 'added';
			feeds = [...feeds, result.data];
			run.onadded?.();
		} else if (result.error === 'already_subscribed') {
			addition.state = 'already';
			return read();
		} else if (result.error === '') {
			const stop = await read();
			if (stop) {
				addition.state = 'unknown';
				return stop;
			}
			// The server may have found the feed under another address than the file's.
			const added = subscribed(entry) || [...keys()].some((key) => !before.has(key));
			addition.state = added ? 'added' : 'failed';
			if (!added) addition.error = '';
		} else {
			addition.state = 'failed';
			addition.error = result.error;
			if (STOPPING.includes(result.error)) return result.error as Stop;
		}
	}

	async function work(): Promise<Stop | undefined> {
		const first = await read();
		if (first) return first;
		let next = 0;
		for (const addition of additions) {
			if (run.stopped()) return 'stopped';
			if (subscribed(addition.entry)) {
				addition.state = 'already';
				change();
				continue;
			}
			// A removal that fails frees nothing: the next chosen one is tried.
			while (feeds.length >= limit) {
				const removal = removals[next++];
				if (!removal) return 'full';
				const stop = await remove(removal);
				change();
				if (stop) return stop;
			}
			const stop = await add(addition);
			change();
			if (stop) return stop;
		}
	}

	const stop = await work();
	for (const addition of additions) if (addition.state === 'waiting') addition.state = 'untried';
	for (const removal of removals) if (removal.state === 'waiting') removal.state = 'kept';
	change();
	return stop;
}
