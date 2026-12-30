import { redirect } from '@sveltejs/kit';
import { browser } from '$app/env';
import { resolve } from '$app/paths';
import { getSession, rememberSession } from '#lib/auth.js';
import { setAccountLocale } from '#lib/i18n/locale.js';

// Static SPA: nothing is rendered on a server. The landing page (+page.ts) is the exception.
export const ssr = false;

// Runs again on every change of page, which is where an expired session shows.
export async function load({ url, fetch }) {
	const onLogin = url.pathname === resolve('/login');
	const onLanding = url.pathname === resolve('/');
	// Prerendering has no visitor to ask about.
	if (!browser) return { unreachable: false, disconnected: false, unreadable: false };
	const {
		state: session,
		locale,
		disconnected = false,
		unreadable = false
	} = await getSession(fetch);
	rememberSession(session);
	// Before anything renders, so the first texts are in the account's language.
	if (locale) setAccountLocale(locale);
	if (session === 'out' && !onLogin && !onLanding) redirect(307, resolve('/login'));
	if (session === 'in' && (onLogin || onLanding)) redirect(307, resolve('/posts'));
	const unreachable = session === 'unknown' && !onLogin && !onLanding;
	return { unreachable, disconnected, unreadable };
}
