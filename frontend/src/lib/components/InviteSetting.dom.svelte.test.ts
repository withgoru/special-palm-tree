import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { goto } from '$app/navigation';
import InviteSetting from './InviteSetting.svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

const answers: Response[] = [];
const fetcher = vi.fn<typeof fetch>(() => Promise.resolve(answers.shift()!));
const json = (body: unknown, status = 200) =>
	new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const list = (...invites: { email: string; joined: boolean }[]) => ({
	invites,
	accounts: invites.filter((invite) => invite.joined).length,
	max_accounts: 10
});
const me = { email: 'owner@example.com', joined: true };
const friend = { email: 'friend@example.com', joined: false };

const settle = () => new Promise((done) => setTimeout(done));
let component: object;

beforeEach(() => vi.stubGlobal('fetch', fetcher));
afterEach(async () => {
	await unmount(component);
	document.body.innerHTML = '';
	answers.length = 0;
	vi.clearAllMocks();
	vi.unstubAllGlobals();
});

async function show(first: Response) {
	answers.push(first);
	component = mount(InviteSetting, { target: document.body });
	await settle();
	flushSync();
}

async function invite(email: string) {
	const input = document.querySelector('input')!;
	input.value = email;
	input.dispatchEvent(new Event('input', { bubbles: true }));
	document.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
	await settle();
	flushSync();
}

describe('InviteSetting', () => {
	it('shows nothing to someone who is not the Owner', async () => {
		await show(json({ error: 'not_found' }, 404));

		expect(document.body.textContent?.trim()).toBe('');
	});

	it('lists, adds and removes, with no button on a joined account', async () => {
		await show(json(list(me)));
		expect(document.body.textContent).toContain('1 of 10 accounts');
		expect(document.querySelectorAll('li button')).toHaveLength(0);

		answers.push(json({ ...list(friend, me), added: true }));
		await invite('Friend@example.com');

		expect(fetcher).toHaveBeenLastCalledWith('/api/invites', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ email: 'Friend@example.com' })
		});
		expect(document.body.textContent).toContain('Invited.');
		expect(document.querySelector('input')!.value).toBe('');

		answers.push(json(list(me)));
		document.querySelector<HTMLButtonElement>('li button')!.click();
		await settle();
		flushSync();

		expect(fetcher.mock.lastCall?.[1]?.method).toBe('DELETE');
		expect(document.querySelectorAll('li')).toHaveLength(1);
		expect(document.activeElement).toBe(document.querySelector('input'));
	});

	it('keeps what was typed when the address is refused', async () => {
		await show(json(list(me)));
		answers.push(json({ error: 'invalid_email' }, 400));

		await invite('nonsense');

		expect(document.body.textContent).toContain('Check the email address.');
		expect(document.querySelector('input')!.value).toBe('nonsense');
		expect(goto).not.toHaveBeenCalled();
	});

	it('says that an invite stays when they signed up meanwhile', async () => {
		await show(json(list(friend, me)));
		answers.push(json(list({ ...friend, joined: true }, me)));

		document.querySelector<HTMLButtonElement>('li button')!.click();
		await settle();
		flushSync();

		expect(document.body.textContent).toContain('They have signed up, so the invite stays.');
		expect(document.body.textContent).not.toContain('Invite removed.');
		expect(document.activeElement).toBe(document.querySelector('input'));
	});

	it('returns to the button when removing fails', async () => {
		await show(json(list(friend, me)));
		answers.push(json({ error: 'unavailable' }, 503));
		const button = document.querySelector<HTMLButtonElement>('li button')!;
		button.focus();

		button.click();
		await settle();
		flushSync();

		expect(document.activeElement).toBe(button);
	});
});
