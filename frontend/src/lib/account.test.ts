import { describe, expect, it, vi } from 'vitest';
import { deleteAccount, isPhrase, logOut, logOutAll } from './account.js';

const answer = (status: number, body: object) =>
	vi.fn(async () => new Response(JSON.stringify(body), { status }));

describe('account calls', () => {
	it('sends the typed phrase with the deletion', async () => {
		const fetcher = answer(200, { status: 'ok' });

		expect(await deleteAccount(fetcher, 'delete my account')).toMatchObject({ ok: true });
		expect(fetcher).toHaveBeenCalledWith('/api/me', {
			method: 'DELETE',
			headers: { 'Content-Type': 'application/json' },
			body: '{"confirm":"delete my account"}'
		});
	});

	it('posts both kinds of logout', async () => {
		const fetcher = answer(200, { status: 'ok' });

		await logOut(fetcher);
		await logOutAll(fetcher);

		expect(fetcher.mock.calls).toEqual([
			['/api/auth/logout', { method: 'POST' }],
			['/api/me/logout-all', { method: 'POST' }]
		]);
	});

	it('reports an expired session', async () => {
		const result = await logOutAll(answer(401, { error: 'unauthorized' }));

		expect(result).toEqual({ ok: false, error: 'unauthorized' });
	});
});

describe('the confirmation phrase', () => {
	it('ignores case, outer spaces and how Hangul is composed', () => {
		expect(isPhrase(' Delete my account ', 'delete my account')).toBe(true);
		expect(isPhrase('계정 삭제'.normalize('NFD'), '계정 삭제')).toBe(true);
	});

	it('takes nothing else', () => {
		expect(isPhrase('delete', 'delete my account')).toBe(false);
		expect(isPhrase('', '계정 삭제')).toBe(false);
	});
});
