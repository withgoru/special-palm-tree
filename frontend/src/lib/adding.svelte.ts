/**
 * Addresses on their way to the server, of one account and for every screen: a screen lists each
 * at once, and it stays across changes of screen until it is stored. One that failed stays, with
 * why, until it is sent again or put away. Only in memory: signing in or out reloads the app.
 */

import { track } from '#lib/analytics.svelte.js';
import { saveUrl } from '#lib/items.js';
import type { Change } from '#lib/reader/store.js';

export interface Adding {
	key: number;
	/** As typed. */
	url: string;
	/** False: nothing is sent to Discord. */
	notify: boolean;
	/** Why it was not stored. Undefined while it is being stored. */
	error?: string;
}

export type Saved = Awaited<ReturnType<typeof saveUrl>>;
/** Told of an answer while the row is still listed, so that the stored link can show first. */
type Listener = (result: Saved, row: Adding) => Promise<unknown>;

let keys = 0;

export class Adder {
	rows = $state<Adding[]>([]);
	#account: string | undefined;
	// Nothing shows who listens.
	// eslint-disable-next-line svelte/prefer-svelte-reactivity
	#listeners = new Set<Listener>();

	/** The account the rows are for. Those of another one are dropped. */
	of(account: string | undefined) {
		if (account === undefined) return;
		if (this.#account !== undefined && this.#account !== account) this.clear();
		this.#account = account;
	}

	/** Signed out or another account, maybe in another tab. */
	changed(change: Change) {
		if (change.account === undefined || change.account === this.#account) return;
		this.#account = change.account ?? undefined;
		this.clear();
	}

	/** Until the result is called. */
	listen(listener: Listener) {
		this.#listeners.add(listener);
		return () => void this.#listeners.delete(listener);
	}

	/** False if this address is already on its way. */
	add(url: string, notify: boolean) {
		if (this.rows.some((row) => row.url === url && row.error === undefined)) return false;
		this.rows = [{ key: ++keys, url, notify }, ...this.rows.filter((row) => row.url !== url)];
		void this.#send(keys);
		return true;
	}

	retry(key: number) {
		const row = this.rows.find((each) => each.key === key);
		if (!row || row.error === undefined) return;
		row.error = undefined;
		void this.#send(key);
	}

	/** The answer for a row that is gone is dropped. */
	remove(key: number) {
		this.rows = this.rows.filter((row) => row.key !== key);
	}

	clear() {
		this.rows = [];
	}

	async #send(key: number) {
		const find = () => this.rows.find((row) => row.key === key);
		const row = find();
		if (!row) return;
		const result = await saveUrl(fetch, row.url, row.notify);
		if (!find()) return;
		if (result.ok) track('url_save');
		// A screen that fails to show it must not leave the row as "being stored".
		await Promise.allSettled([...this.#listeners].map((listener) => listener(result, row)));
		const after = find();
		if (!after) return;
		// unauthorized: the screen goes to the login.
		if (result.ok || result.error === 'unauthorized') this.remove(key);
		else after.error = result.error;
	}
}

export const adding = new Adder();
