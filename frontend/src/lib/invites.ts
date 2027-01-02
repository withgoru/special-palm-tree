/** The Owner's invite list (backend/src/api/invites.py). */

import { call } from '#lib/feeds.js';

type Fetch = typeof fetch;

export interface Invite {
	email: string;
	/** An account with this address exists. */
	joined: boolean;
}

export interface InviteList {
	invites: Invite[];
	accounts: number;
	max_accounts: number;
}

const isList = (data: unknown) => Array.isArray((data as InviteList | null)?.invites);

const PATH = '/api/invites';

const send = (method: string, email: string): RequestInit => ({
	method,
	headers: { 'Content-Type': 'application/json' },
	body: JSON.stringify({ email })
});

/** not_found for everyone but the Owner. */
export function getInvites(fetcher: Fetch) {
	return call<InviteList>(fetcher, PATH, isList);
}

export function addInvite(fetcher: Fetch, email: string) {
	return call<InviteList & { added: boolean }>(fetcher, PATH, isList, send('POST', email));
}

export function removeInvite(fetcher: Fetch, email: string) {
	return call<InviteList>(fetcher, PATH, isList, send('DELETE', email));
}
