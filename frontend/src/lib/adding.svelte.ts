/**
 * Addresses on their way to the server. A screen lists each at once and drops it when it is stored;
 * one that failed stays, with why, until it is sent again or put away.
 */

import { saveUrl } from '#lib/items.js';

export interface Adding {
	key: number;
	/** As typed. */
	url: string;
	/** Why it was not stored. Undefined while it is being stored. */
	error?: string;
}

export type Saved = Awaited<ReturnType<typeof saveUrl>>;
/** Returns the error code under which the row stays, or undefined to drop it. */
type Answered = (result: Saved, row: Adding) => Promise<string | undefined>;

// The server takes one save of a user at a time, so the requests of all screens wait in one line.
let line: Promise<unknown> = Promise.resolve();
let keys = 0;

export class Adder {
	rows = $state<Adding[]>([]);
	#notify: boolean;
	#answered: Answered;

	/** notify false: nothing is sent to Discord. */
	constructor(notify: boolean, answered: Answered) {
		this.#notify = notify;
		this.#answered = answered;
	}

	/** False if this address is already on its way. */
	add(url: string) {
		if (this.rows.some((row) => row.url === url && row.error === undefined)) return false;
		this.rows = [{ key: ++keys, url }, ...this.rows.filter((row) => row.url !== url)];
		this.#send(keys);
		return true;
	}

	retry(key: number) {
		const row = this.rows.find((each) => each.key === key);
		if (!row || row.error === undefined) return;
		row.error = undefined;
		this.#send(key);
	}

	/** A row that is put away before its turn is not sent. */
	remove(key: number) {
		this.rows = this.rows.filter((row) => row.key !== key);
	}

	clear() {
		this.rows = [];
	}

	#send(key: number) {
		const find = () => this.rows.find((row) => row.key === key);
		line = line
			.then(async () => {
				const row = find();
				if (!row) return;
				const result = await saveUrl(fetch, row.url, this.#notify);
				if (!find()) return;
				const error = await this.#answered(result, row);
				const after = find();
				if (!after) return;
				if (error === undefined) this.remove(key);
				else after.error = error;
			})
			// One that broke must not hold the others back.
			.catch(() => {});
	}
}
