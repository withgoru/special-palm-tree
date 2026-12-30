/** The account calls (backend/src/api/auth.py and me.py). */

import { call } from '#lib/feeds.js';

type Fetch = typeof fetch;

const ok = () => true;

export function logOut(fetcher: Fetch) {
	return call<unknown>(fetcher, '/api/auth/logout', ok, { method: 'POST' });
}

export function logOutAll(fetcher: Fetch) {
	return call<unknown>(fetcher, '/api/me/logout-all', ok, { method: 'POST' });
}

export function deleteAccount(fetcher: Fetch, confirm: string) {
	return call<unknown>(fetcher, '/api/me', ok, {
		method: 'DELETE',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ confirm })
	});
}

/** The same comparison as is_delete_phrase in backend/src/core/auth.py. */
export function isPhrase(typed: string, phrase: string) {
	return typed.normalize('NFC').trim().toLowerCase() === phrase;
}
