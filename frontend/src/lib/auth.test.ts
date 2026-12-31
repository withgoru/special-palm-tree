import { describe, expect, it, vi } from 'vitest';
import {
	getSession,
	isEmail,
	rememberSession,
	SESSION_TIMEOUT,
	requestCode,
	secondsLeft,
	toCode,
	verifyCode,
	wasSignedIn
} from './auth';

const answer = (status: number, body: unknown) =>
	vi.fn<typeof fetch>(async () => new Response(JSON.stringify(body), { status }));
const offline = vi.fn<typeof fetch>(async () => {
	throw new TypeError('offline');
});

const request = { email: 'a@example.com', turnstile_token: 't', locale: 'ko' };
const check = { email: 'a@example.com', code: '012345', shown_locale: 'ko' } as const;

describe('requestCode', () => {
	it('posts JSON to the API', async () => {
		const fetcher = answer(200, { status: 'ok' });

		expect(await requestCode(fetcher, request)).toBe('sent');
		expect(fetcher).toHaveBeenCalledWith('/api/auth/request', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify(request)
		});
	});

	it.each([
		[400, 'turnstile_failed', 'human'],
		[400, 'invalid_email', 'email'],
		[400, 'invalid_request', 'failed'],
		[503, 'unavailable', 'failed']
	])('maps %i %s to %s', async (status, error, expected) => {
		expect(await requestCode(answer(status, { error }), request)).toBe(expected);
	});

	it('fails without a network', async () => {
		expect(await requestCode(offline, request)).toBe('failed');
	});
});

describe('verifyCode', () => {
	it.each([
		[200, { status: 'ok' }, 'signed_in'],
		[400, { error: 'invalid_code' }, 'code'],
		[403, { error: 'signup_closed' }, 'closed'],
		[403, { error: 'forbidden_origin' }, 'failed'],
		[502, null, 'failed']
	])('maps %i %j to %s', async (status, body, expected) => {
		expect(await verifyCode(answer(status, body), check)).toBe(expected);
	});
});

describe('getSession', () => {
	it.each([
		[200, 'in'],
		[401, 'out'],
		[500, 'unknown']
	])('maps %i to %s', async (status, expected) => {
		expect((await getSession(answer(status, {}))).state).toBe(expected);
	});

	it('reads the account locale', async () => {
		expect(await getSession(answer(200, { locale: 'ko' }))).toEqual({ state: 'in', locale: 'ko' });
		expect((await getSession(answer(200, { locale: 'fr' }))).locale).toBeUndefined();
	});

	it('does not sign out without a network', async () => {
		expect(await getSession(offline)).toEqual({ state: 'unknown' });
	});

	it('gives up on a server that does not answer', async () => {
		vi.useFakeTimers();
		const silent = vi.fn<typeof fetch>(
			(_input, init) =>
				new Promise((_resolve, reject) =>
					init?.signal?.addEventListener('abort', () => reject(new Error('aborted')))
				)
		);
		const session = getSession(silent);

		await vi.advanceTimersByTimeAsync(SESSION_TIMEOUT);

		expect(await session).toEqual({ state: 'unknown' });
		expect(SESSION_TIMEOUT).toBeLessThanOrEqual(3000);
		vi.useRealTimers();
	});

	it('reads the account value', async () => {
		expect((await getSession(answer(200, { account: 'abc' }))).account).toBe('abc');
		expect((await getSession(answer(200, { account: null }))).account).toBeUndefined();
	});
});

describe('input helpers', () => {
	it.each([
		['a@example.com', true],
		['a@example', false],
		['a b@example.com', false],
		['', false]
	])('isEmail(%j) is %s', (value, expected) => {
		expect(isEmail(value)).toBe(expected);
	});

	it('keeps six digits', () => {
		expect(toCode(' 012 345 ')).toBe('012345');
		expect(toCode('ab1234567')).toBe('123456');
	});

	it('counts whole seconds down to zero', () => {
		expect(secondsLeft(60_000, 0)).toBe(60);
		expect(secondsLeft(60_000, 59_001)).toBe(1);
		expect(secondsLeft(60_000, 90_000)).toBe(0);
	});
});

describe('rememberSession', () => {
	it('keeps the flag only while signed in', () => {
		const store = new Map<string, string>();
		vi.stubGlobal('localStorage', {
			getItem: (key: string) => store.get(key) ?? null,
			setItem: (key: string, value: string) => store.set(key, value),
			removeItem: (key: string) => store.delete(key)
		});

		rememberSession('in');
		rememberSession('unknown');
		expect(store.get('signed-in')).toBe('1');
		expect(wasSignedIn()).toBe(true);
		rememberSession('out');
		expect(store.has('signed-in')).toBe(false);
		vi.unstubAllGlobals();
	});
});
