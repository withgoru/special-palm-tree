import { redirect } from '@sveltejs/kit';
import { resolve } from '$app/paths';
import { getSession } from '#lib/auth.js';

// Static SPA: nothing is rendered on a server.
export const ssr = false;

// Runs again on every change of page, which is where an expired session shows.
export async function load({ url, fetch }) {
	const onLogin = url.pathname === resolve('/login');
	const session = await getSession(fetch);
	if (session === 'out' && !onLogin) redirect(307, resolve('/login'));
	if (session === 'in' && onLogin) redirect(307, resolve('/'));
	return { unreachable: session === 'unknown' && !onLogin };
}
