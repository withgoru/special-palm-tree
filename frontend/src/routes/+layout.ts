import { redirect } from '@sveltejs/kit';
import { browser } from '$app/env';
import { resolve } from '$app/paths';
import { getSession, rememberSession, wasSignedIn } from '#lib/auth.js';
import { setAccountLocale } from '#lib/i18n/locale.js';
import { currentAccount, expiryNotice, soon, sync } from '#lib/reader/store.js';

// Static SPA: nothing is rendered on a server. The landing page (+page.ts) is the exception.
export const ssr = false;

// Runs again on every change of page, which is where an expired session shows.
export async function load({ url, fetch }) {
	const onLogin = url.pathname === resolve('/login');
	const onLanding = url.pathname === resolve('/');
	// Prerendering has no visitor to ask about.
	if (!browser) {
		return {
			unreachable: false,
			disconnected: false,
			unreadable: false,
			offlineReader: false,
			account: undefined,
			expired: false
		};
	}
	// Read while the server is asked: it is needed when no answer comes.
	const stored = soon(currentAccount, 2000);
	const {
		state: session,
		locale,
		disconnected = false,
		unreadable = false,
		account: confirmed
	} = await getSession(fetch);
	rememberSession(session);
	// Before anything renders, so the first texts are in the account's language.
	if (locale) setAccountLocale(locale);
	// Before the redirects: articles expire at every start, signed in or not.
	await soon(() => sync(confirmed));
	if (session === 'out' && !onLogin && !onLanding) redirect(307, resolve('/login'));
	if (session === 'in' && (onLogin || onLanding)) redirect(307, resolve('/posts'));
	// Without an answer, the reader opens for a browser that last had a session.
	const offlineReader = session === 'unknown' && wasSignedIn();
	const account = confirmed ?? (offlineReader ? await stored : undefined);
	const onReader = url.pathname === resolve('/reader');
	const unreachable =
		session === 'unknown' && !onLogin && !onLanding && !(onReader && offlineReader);
	const expired = expiryNotice();
	return { unreachable, disconnected, unreadable, offlineReader, account, expired };
}
