/** The "keep in Reader" buttons of a list of rows: what this device holds, and the one press. */

import { onMount } from 'svelte';
import { SvelteMap } from 'svelte/reactivity';
import { goto } from '$app/navigation';
import { resolve } from '$app/paths';
import { track } from '#lib/analytics.svelte.js';
import type { Item } from '#lib/items.js';
import { keep } from '#lib/reader/keep.js';
import { articleQuery } from '#lib/reader/path.js';
import { keptArticles, soon, watch } from '#lib/reader/store.js';

export class Keeper {
	// The id of each kept article by its address.
	#kept = new SvelteMap<string, string>();
	#keeping = $state<number>();
	#errors = $state<Record<number, string>>({});
	#justKept = $state<number>();
	#account: () => string | undefined;
	#from: 'addresses' | undefined;

	/**
	 * Made while a component is set up. account: undefined if none is known. from: the tab of
	 * /reader these rows are on, if they are.
	 */
	constructor(account: () => string | undefined, from?: 'addresses') {
		this.#account = account;
		this.#from = from;
		$effect(() => {
			void this.#read();
		});
		onMount(() =>
			watch((change) => {
				if (change.account !== undefined && change.account !== account()) this.#kept.clear();
				else void this.#read();
			})
		);
	}

	async #read() {
		const account = this.#account();
		const found = account ? await soon(() => keptArticles(account), 2000) : undefined;
		if (account !== this.#account()) return;
		this.#kept.clear();
		for (const [url, id] of found ?? []) this.#kept.set(url, id);
	}

	/** What the row of an item shows. Undefined: nothing can be kept. */
	state(item: Item) {
		if (!this.#account()) return undefined;
		return {
			kept: this.#kept.has(item.url),
			keeping: this.#keeping === item.id,
			error: this.#errors[item.id],
			done: this.#justKept === item.id
		};
	}

	/**
	 * Keeps an item, or opens what is kept. Why it failed shows in its row; 'not_found' (the item is
	 * gone) and 'unauthorized' are for the caller to act on.
	 */
	async press(item: Item) {
		const account = this.#account();
		if (!account) return;
		const id = this.#kept.get(item.url);
		if (id !== undefined) {
			// eslint-disable-next-line svelte/no-navigation-without-resolve -- built with resolve()
			void goto(`${resolve('/reader')}${articleQuery(id, this.#from)}`);
			return;
		}
		// The server takes one at a time.
		if (this.#keeping !== undefined) {
			this.#errors[item.id] = 'reader_busy';
			return;
		}
		delete this.#errors[item.id];
		this.#justKept = undefined;
		this.#keeping = item.id;
		const source = item.feed_id === null ? '' : item.source;
		const result = await keep(fetch, account, {
			id: item.id,
			url: item.url,
			// An address standing in for a title: the page's own is better.
			title: item.title === item.url ? '' : item.title,
			source
		});
		this.#keeping = undefined;
		if (!result.ok) {
			if (result.error === 'unauthorized' || result.error === 'not_found') return result.error;
			this.#errors[item.id] = result.error;
			return;
		}
		this.#kept.set(item.url, result.id);
		this.#justKept = item.id;
		track('reader_save');
		return 'kept';
	}
}
