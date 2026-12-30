/** The sign-in calls of /api (backend/src/api/auth.py and me.py) and what their answers mean. */

import { isLocale, type Locale } from '#lib/i18n/locale.js';

type Fetch = typeof fetch;

/** How long "send again" stays disabled (user-flow.md section 2). */
export const RESEND_SECONDS = 60;

async function send(fetcher: Fetch, path: string, body: object) {
	try {
		const response = await fetcher(path, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify(body)
		});
		const data: unknown = await response.json().catch(() => null);
		const error = (data as { error?: unknown } | null)?.error;
		return { ok: response.ok, error: typeof error === 'string' ? error : '' };
	} catch {
		return { ok: false, error: '' };
	}
}

export async function requestCode(
	fetcher: Fetch,
	body: { email: string; turnstile_token: string; locale: string }
) {
	const { ok, error } = await send(fetcher, '/api/auth/request', body);
	if (ok) return 'sent';
	if (error === 'turnstile_failed') return 'human';
	if (error === 'invalid_email') return 'email';
	return 'failed';
}

export async function verifyCode(
	fetcher: Fetch,
	// locale: a choice, which the account takes over. shown_locale: for a new account only.
	body: { email: string; code: string; locale?: Locale; shown_locale: Locale }
) {
	const { ok, error } = await send(fetcher, '/api/auth/verify', body);
	if (ok) return 'signed_in';
	if (error === 'invalid_code') return 'code';
	if (error === 'signup_closed') return 'closed';
	return 'failed';
}

/** 'unknown' when the server gave no verdict: that is not the same as signed out. */
export async function getSession(fetcher: Fetch): Promise<{
	state: 'in' | 'out' | 'unknown';
	locale?: Locale;
	disconnected?: true;
	unreadable?: true;
}> {
	try {
		const response = await fetcher('/api/me');
		if (response.status === 401) return { state: 'out' };
		if (!response.ok) return { state: 'unknown' };
		const data = (await response.json()) as {
			locale?: unknown;
			webhook_status?: unknown;
		} | null;
		const locale = data?.locale;
		return {
			state: 'in',
			locale: isLocale(locale) ? (locale as Locale) : undefined,
			// Discord refused the webhook: every screen says so.
			...(data?.webhook_status === 'invalid' && { disconnected: true }),
			// The server cannot open the saved address: nothing is sent either.
			...(data?.webhook_status === 'unreadable' && { unreadable: true })
		};
	} catch {
		return { state: 'unknown' };
	}
}

/**
 * Whether this browser last had a session, for the script in src/app.html. Only a hint for where
 * "/" goes: no answer from the server leaves it as it was.
 */
export function rememberSession(state: 'in' | 'out' | 'unknown') {
	try {
		if (state === 'in') localStorage.setItem('signed-in', '1');
		else if (state === 'out') localStorage.removeItem('signed-in');
	} catch {
		// Storage is blocked.
	}
}

/** A format check only; the server decides. Mirrors normalize_email in backend/src/core/auth.py. */
export function isEmail(value: string) {
	return value.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
}

/** Keeps the digits, so that a pasted "123 456" works. */
export function toCode(value: string) {
	return value.replace(/\D/g, '').slice(0, 6);
}

export function secondsLeft(until: number, now: number) {
	return Math.max(0, Math.ceil((until - now) / 1000));
}
