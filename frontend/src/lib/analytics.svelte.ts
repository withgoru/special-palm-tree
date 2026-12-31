/**
 * Google Tag Manager, loaded only after consent (design.md section 7). What goes into dataLayer
 * here is the whole contract with the container: never add addresses, titles, names or queries.
 */

export type Choice = 'granted' | 'denied';

type Events = {
	login: undefined;
	feed_subscribe: undefined;
	feed_unsubscribe: undefined;
	item_open: { item_type: 'feed' | 'saved_url' };
	item_save: undefined;
	item_unsave: undefined;
	url_save: undefined;
	notify_toggle: { state: 'on' | 'off' };
	webhook_save: undefined;
	webhook_remove: undefined;
	reader_save: undefined;
	reader_open: undefined;
};

declare global {
	interface Window {
		dataLayer?: object[];
	}
}

const STORED = 'analytics-consent';
/** Set across the reload after a withdrawal, so that late cookie writes are removed too. */
const CLEAN = 'analytics-clean';

/** enabled: the server has a container. choice: undefined until the user answers. */
export const consent = $state<{ enabled: boolean; choice?: Choice }>({ enabled: false });

let containerId = '';
let loaded = false;

function stored(): Choice | undefined {
	try {
		const value = localStorage.getItem(STORED);
		return value === 'granted' || value === 'denied' ? value : undefined;
	} catch {
		// Storage is blocked: the choice lasts as long as the page.
		return consent.choice;
	}
}

/** Removes the cookies of Google Analytics, which may sit on a parent domain. */
function clearCookies() {
	const names = document.cookie
		.split(';')
		.map((cookie) => cookie.split('=')[0].trim())
		.filter((name) => /^(_ga$|_ga_|_gid$|_gcl_)/.test(name));
	const labels = location.hostname.split('.');
	const domains = [
		'',
		...labels.slice(0, -1).map((_, i) => `; domain=.${labels.slice(i).join('.')}`)
	];
	for (const name of names) {
		for (const domain of domains) document.cookie = `${name}=; max-age=0; path=/${domain}`;
	}
}

/** Without the query string. */
const address = () => location.origin + location.pathname;

export function pageView() {
	if (!loaded || stored() !== 'granted') return;
	window.dataLayer?.push({
		event: 'page_view',
		page_location: address(),
		item_type: undefined,
		state: undefined
	});
}

/** For an action that succeeded. Without consent it is dropped, not kept for later. */
export function track<Name extends keyof Events>(
	name: Name,
	...[values]: Events[Name] extends undefined ? [] : [Events[Name]]
) {
	if (!loaded || stored() !== 'granted') return;
	// Both keys every time, so that no event keeps the value of an earlier one.
	window.dataLayer?.push({ event: name, item_type: undefined, state: undefined, ...values });
}

function load() {
	if (loaded || !containerId) return;
	loaded = true;
	// What Google's snippet does, from this origin's code, so that the CSP needs no inline script.
	window.dataLayer ??= [];
	// The address is here too: the Google tag reads it when the container starts.
	window.dataLayer.push({ 'gtm.start': Date.now(), event: 'gtm.js', page_location: address() });
	const script = document.createElement('script');
	script.async = true;
	script.src = `https://www.googletagmanager.com/gtm.js?id=${containerId}`;
	document.head.append(script);
	// The screen on which measuring starts.
	pageView();
}

export function choose(choice: Choice) {
	consent.choice = choice;
	try {
		localStorage.setItem(STORED, choice);
	} catch {
		// Storage is blocked: asked again on the next load.
	}
	if (choice === 'granted') return load();
	clearCookies();
	if (!loaded) return;
	// A script that runs cannot be taken back: only a new page is without it.
	loaded = false;
	try {
		sessionStorage.setItem(CLEAN, '1');
	} catch {
		// The cookies were removed above.
	}
	location.reload();
}

/** A choice made in another tab holds here too. */
function follow(event: StorageEvent) {
	if (event.key !== STORED && event.key !== null) return;
	const choice = stored();
	if (loaded && choice !== 'granted') {
		loaded = false;
		try {
			// The new page removes what this one's scripts write while leaving.
			sessionStorage.setItem(CLEAN, '1');
		} catch {
			// Storage is blocked.
		}
		return location.reload();
	}
	consent.choice = choice;
	if (choice === 'granted') load();
}

/** Reads the container once per page. Without one, nothing is asked and nothing is loaded. */
export async function startAnalytics(fetcher: typeof fetch) {
	try {
		if (sessionStorage.getItem(CLEAN)) {
			sessionStorage.removeItem(CLEAN);
			clearCookies();
		}
	} catch {
		// Storage is blocked.
	}
	let id: unknown;
	try {
		const response = await fetcher('/api/config');
		if (!response.ok) return;
		id = ((await response.json()) as { gtm_id?: unknown } | null)?.gtm_id;
	} catch {
		return;
	}
	if (typeof id !== 'string' || !/^GTM-[A-Z0-9]+$/.test(id)) return;
	containerId = id;
	consent.enabled = true;
	consent.choice = stored();
	window.addEventListener('storage', follow);
	if (consent.choice === 'granted') load();
}
