import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

type Script = { src?: string };

let scripts: Script[];
let reload: ReturnType<typeof vi.fn>;
let cookies: string[];
const store = new Map<string, string>();
const session = new Map<string, string>();

const storage = (map: Map<string, string>) => ({
	getItem: (key: string) => map.get(key) ?? null,
	setItem: (key: string, value: string) => void map.set(key, value),
	removeItem: (key: string) => void map.delete(key)
});

const config = (gtm_id: unknown) => async () => new Response(JSON.stringify({ gtm_id }));

beforeEach(() => {
	vi.resetModules();
	store.clear();
	session.clear();
	scripts = [];
	cookies = [];
	reload = vi.fn();
	vi.stubGlobal('window', { addEventListener: () => {} });
	vi.stubGlobal('document', {
		createElement: () => ({}),
		head: { append: (script: Script) => scripts.push(script) },
		get cookie() {
			return '_ga=1; _ga_ABC=2; other=3';
		},
		set cookie(value: string) {
			cookies.push(value);
		}
	});
	vi.stubGlobal('location', {
		origin: 'https://spt.example.com',
		pathname: '/feeds',
		search: '?q=secret',
		hostname: 'spt.example.com',
		reload
	});
	vi.stubGlobal('localStorage', storage(store));
	vi.stubGlobal('sessionStorage', storage(session));
});

afterEach(() => void vi.unstubAllGlobals());

/** dataLayer without the entry that starts the container. */
const events = () => (window.dataLayer ?? []).filter((entry) => !('gtm.start' in entry));

describe('analytics', () => {
	it.each([null, '', 'G-ABC', 'GTM-a b', 7])('does nothing for the id %j', async (id) => {
		const a = await import('./analytics.svelte.js');
		await a.startAnalytics(config(id));
		a.choose('granted');
		a.track('login');

		expect(a.consent.enabled).toBe(false);
		expect(scripts).toEqual([]);
		expect(window.dataLayer).toBeUndefined();
	});

	it('loads nothing before consent and drops what happened', async () => {
		const a = await import('./analytics.svelte.js');
		await a.startAnalytics(config('GTM-ABC1'));
		a.pageView();
		a.track('login');

		expect(a.consent.enabled).toBe(true);
		expect(scripts).toEqual([]);
		expect(window.dataLayer).toBeUndefined();
	});

	it('sends exactly the contract after consent', async () => {
		const a = await import('./analytics.svelte.js');
		await a.startAnalytics(config('GTM-ABC1'));
		a.choose('granted');
		a.track('item_open', { item_type: 'saved_url' });
		a.track('notify_toggle', { state: 'off' });
		a.track('url_save');

		expect(scripts.map(({ src }) => src)).toEqual([
			'https://www.googletagmanager.com/gtm.js?id=GTM-ABC1'
		]);
		const empty = { item_type: undefined, state: undefined };
		expect(events()).toStrictEqual([
			{ event: 'page_view', page_location: 'https://spt.example.com/feeds', ...empty },
			{ event: 'item_open', ...empty, item_type: 'saved_url' },
			{ event: 'notify_toggle', ...empty, state: 'off' },
			{ event: 'url_save', ...empty }
		]);
	});

	it('loads at once for a stored consent, and not for a stored refusal', async () => {
		store.set('analytics-consent', 'denied');
		let a = await import('./analytics.svelte.js');
		await a.startAnalytics(config('GTM-ABC1'));
		expect(scripts).toEqual([]);

		vi.resetModules();
		store.set('analytics-consent', 'granted');
		a = await import('./analytics.svelte.js');
		await a.startAnalytics(config('GTM-ABC1'));
		expect(scripts).toHaveLength(1);
	});

	it('stops, removes the cookies and reloads on withdrawal', async () => {
		const a = await import('./analytics.svelte.js');
		await a.startAnalytics(config('GTM-ABC1'));
		a.choose('granted');
		const before = events().length;
		a.choose('denied');
		a.track('login');

		expect(events()).toHaveLength(before);
		expect(reload).toHaveBeenCalledOnce();
		expect(cookies).toContain('_ga=; max-age=0; path=/');
		expect(cookies).toContain('_ga_ABC=; max-age=0; path=/; domain=.example.com');
		expect(cookies.some((cookie) => cookie.startsWith('other'))).toBe(false);
		expect(session.get('analytics-clean')).toBe('1');
	});

	it('does not reload for a refusal before anything was loaded', async () => {
		const a = await import('./analytics.svelte.js');
		await a.startAnalytics(config('GTM-ABC1'));
		a.choose('denied');

		expect(reload).not.toHaveBeenCalled();
		expect(store.get('analytics-consent')).toBe('denied');
	});

	it('sends nothing once another tab withdrew', async () => {
		const a = await import('./analytics.svelte.js');
		await a.startAnalytics(config('GTM-ABC1'));
		a.choose('granted');
		const before = events().length;
		store.set('analytics-consent', 'denied');
		a.track('login');
		a.pageView();

		expect(events()).toHaveLength(before);
	});
});

describe('the container start', () => {
	it('carries the address without the query', async () => {
		const a = await import('./analytics.svelte.js');
		await a.startAnalytics(config('GTM-ABC1'));
		a.choose('granted');

		expect(window.dataLayer?.[0]).toMatchObject({
			event: 'gtm.js',
			page_location: 'https://spt.example.com/feeds'
		});
	});
});
