/**
 * Saved links are stored before their pages are read; the server's job, which runs every minute,
 * fills them in. While a screen shows one, it reads again every so often.
 */

export const PENDING_MS = 10_000;
/** Five minutes of a visible page. Opening the screen again starts over. */
export const PENDING_TRIES = 30;

/** Calls read until stopped, at most PENDING_TRIES times, and not while the page is hidden. */
export function pollPending(read: () => Promise<unknown>) {
	let left = PENDING_TRIES;
	let timer: ReturnType<typeof setTimeout> | undefined;
	let reading = false;
	let stopped = false;
	const wait = () => {
		clearTimeout(timer);
		if (stopped || left <= 0 || document.visibilityState !== 'visible') return;
		timer = setTimeout(again, PENDING_MS);
	};
	async function again() {
		if (reading) return;
		reading = true;
		left--;
		await read();
		reading = false;
		wait();
	}
	// Back on the screen: what is there may be long done.
	const shown = () => {
		clearTimeout(timer);
		if (document.visibilityState === 'visible' && left > 0) void again();
	};
	document.addEventListener('visibilitychange', shown);
	wait();
	return () => {
		stopped = true;
		clearTimeout(timer);
		document.removeEventListener('visibilitychange', shown);
	};
}
