import { redirect } from '@sveltejs/kit';
import { resolve } from '$app/paths';
import { getSession } from '#lib/auth.js';
import { setAccountLocale } from '#lib/i18n/locale.js';

// Static SPA: nothing is rendered on a server.
export const ssr = false;

// Runs again on every change of page, which is where an expired session shows.
export async function load({ url, fetch }) {
	const onLogin = url.pathname === resolve('/login');
	const {
		state: session,
		locale,
		disconnected = false,
		unreadable = false
	} = await getSession(fetch);
	// Before anything renders, so the first texts are in the account's language.
	if (locale) setAccountLocale(locale);
	if (session === 'out' && !onLogin) redirect(307, resolve('/login'));
	if (session === 'in' && onLogin) redirect(307, resolve('/'));
	return { unreachable: session === 'unknown' && !onLogin, disconnected, unreadable };
}
