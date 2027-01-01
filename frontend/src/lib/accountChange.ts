/** For a screen that shows what is on the server: another tab may sign out or change the account. */

import { invalidateAll } from '$app/navigation';
import { watch } from '#lib/reader/store.js';

/**
 * Until the result is called: on such a change, clear drops what is on screen and every answer on
 * its way, the app asks who is signed in (which leads to the login if nobody is), and reload reads
 * again. account: the one the screen is for.
 */
export function followAccount(
	account: () => string | undefined,
	clear: () => void,
	reload: () => unknown
) {
	let left = false;
	let latest = 0;
	const stop = watch(async (change) => {
		if (change.account === undefined || change.account === account()) return;
		const seen = ++latest;
		clear();
		await invalidateAll();
		if (!left && seen === latest) void reload();
	});
	return () => {
		left = true;
		stop();
	};
}
