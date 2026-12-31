import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { activate, install, NAVIGATION_TIMEOUT, respond, type Env } from './offline.js';

const ORIGIN = 'https://app.test';
const JS = '/_app/immutable/entry/start.a.js';
const CSS = '/_app/immutable/assets/0.b.css';
const FONT = '/_app/immutable/assets/suit.c.woff2';

const reply = (type: string, body = '', status = 200) =>
	new Response(body, { status, headers: { 'Content-Type': type } });

/** In memory, keyed by URL. */
function fakeCaches() {
	const stores = new Map<string, Map<string, Response>>();
	const open = async (name: string) => {
		if (!stores.has(name)) stores.set(name, new Map());
		const store = stores.get(name)!;
		return {
			put: async (url: string, response: Response) => void store.set(url, response),
			keys: async () => [...store.keys()].map((url) => ({ url })),
			delete: async (request: { url: string }) => store.delete(request.url)
		};
	};
	return {
		stores,
		open,
		keys: async () => [...stores.keys()],
		delete: async (name: string) => stores.delete(name),
		match: async (url: string, { cacheName }: { cacheName: string }) =>
			stores.get(cacheName)?.get(url)?.clone()
	};
}

let server: Record<string, () => Response>;
let store: ReturnType<typeof fakeCaches>;
let env: Env;
const fetcher = vi.fn<typeof fetch>(async (input) => {
	const url = typeof input === 'string' ? input : (input as Request).url;
	return server[new URL(url).pathname]?.() ?? reply('text/plain', '', 404);
});

beforeEach(() => {
	server = {
		'/200.html': () => reply('text/html; charset=utf-8', `<script>import("${JS}")</script>`),
		[JS]: () => reply('text/javascript; charset=utf-8', 'js'),
		[CSS]: () => reply('text/css; charset=utf-8', 'css'),
		[FONT]: () => reply('font/woff2', 'font')
	};
	store = fakeCaches();
	env = {
		fetch: fetcher as typeof fetch,
		caches: store as unknown as CacheStorage,
		origin: ORIGIN,
		version: '1',
		files: [JS, CSS, FONT],
		screens: ['/posts', '/reader', '/settings']
	};
	fetcher.mockClear();
});
afterEach(() => vi.useRealTimers());

const request = (path: string, mode = 'cors', method = 'GET') =>
	({ url: new URL(path, ORIGIN).href, mode, method }) as Request;
const answer = (path: string, mode?: string, method?: string) =>
	respond(env, request(path, mode, method), () => {});

describe('install', () => {
	it('keeps the shell, scripts and styles, and no font', async () => {
		await install(env);
		expect([...store.stores.get('spt-shell-1')!.keys()]).toEqual(
			['/200.html', JS, CSS].map((path) => ORIGIN + path)
		);
	});

	it.each([
		['a missing file', JS, () => reply('text/plain', '', 404)],
		['a page instead of a script', JS, () => reply('text/html', '<html>')],
		['a page instead of a style', CSS, () => reply('text/html', '<html>')],
		['a failed shell', '/200.html', () => reply('text/html', '', 500)],
		[
			'a shell of another build',
			'/200.html',
			() => reply('text/html', 'import("/_app/immutable/entry/start.z.js")')
		]
	])('fails on %s and stores nothing', async (_, path, response) => {
		server[path] = response;
		await expect(install(env)).rejects.toThrow();
		expect(store.stores.size).toBe(0);
	});
});

describe('activate', () => {
	it('drops the caches and fonts of earlier builds', async () => {
		await (await store.open('spt-shell-0')).put(`${ORIGIN}/200.html`, reply('text/html'));
		const fonts = await store.open('spt-fonts');
		await fonts.put(ORIGIN + FONT, reply('font/woff2'));
		await fonts.put(`${ORIGIN}/_app/immutable/assets/old.d.woff2`, reply('font/woff2'));
		await install(env);
		await activate(env);
		expect([...store.stores.keys()].sort()).toEqual(['spt-fonts', 'spt-shell-1']);
		expect([...store.stores.get('spt-fonts')!.keys()]).toEqual([ORIGIN + FONT]);
	});
});

describe('respond', () => {
	beforeEach(async () => {
		await install(env);
		fetcher.mockClear();
	});

	it.each<[string, string?, string?]>([
		['/api/me'],
		['/api/posts', 'navigate'],
		['/health', 'navigate'],
		['/', 'navigate'],
		['/licenses/SUIT-OFL.txt', 'navigate'],
		['https://challenges.cloudflare.com/turnstile/v0/api.js'],
		['/_app/version.json'],
		['/posts', 'navigate', 'POST']
	])('leaves %s to the browser', (path, mode, method) => {
		expect(answer(path, mode, method)).toBeUndefined();
	});

	it('serves scripts from the cache', async () => {
		expect(await (await answer(JS))!.text()).toBe('js');
		expect(fetcher).not.toHaveBeenCalled();
	});

	it('navigates over the network and does not store what it gets', async () => {
		server['/posts'] = () => reply('text/html', 'fresh');
		expect(await (await answer('/posts', 'navigate'))!.text()).toBe('fresh');
		expect(fetcher).toHaveBeenCalledWith(expect.anything(), { cache: 'no-store' });
		expect(await store.stores.get('spt-shell-1')!.get(`${ORIGIN}/200.html`)!.clone().text()).toBe(
			`<script>import("${JS}")</script>`
		);
		expect(store.stores.get('spt-shell-1')!.size).toBe(3);
	});

	it.each([
		['no network', () => Promise.reject(new TypeError('offline'))],
		['a server error', async () => reply('text/html', '', 502)]
	])('uses the cached shell on %s', async (_, network) => {
		fetcher.mockImplementationOnce(network);
		expect(await (await answer('/settings/', 'navigate'))!.text()).toContain(JS);
	});

	it('waits for the network only so long', async () => {
		vi.useFakeTimers();
		fetcher.mockImplementationOnce(() => new Promise<Response>(() => {}));
		const response = answer('/posts', 'navigate')!;
		await vi.advanceTimersByTimeAsync(NAVIGATION_TIMEOUT);
		expect(await (await response).text()).toContain(JS);
	});

	it('opens the reader from the cache without asking the network', async () => {
		expect(await (await answer('/reader?item=1', 'navigate'))!.text()).toContain(JS);
		expect(fetcher).not.toHaveBeenCalled();
	});

	it('keeps a font once it is used', async () => {
		expect(await (await answer(FONT))!.text()).toBe('font');
		await vi.waitFor(() => expect(store.stores.get('spt-fonts')?.size).toBe(1));
		fetcher.mockClear();
		expect(await (await answer(FONT))!.text()).toBe('font');
		expect(fetcher).not.toHaveBeenCalled();
	});
});

describe('the policy of the shell', () => {
	const shell = '<script>start()</script>';
	const answer = (policy: string) => async (input: RequestInfo | URL) => {
		const path = new URL(String(input)).pathname;
		if (path === '/200.html') {
			return new Response(shell, {
				headers: { 'Content-Type': 'text/html', 'Content-Security-Policy': policy }
			});
		}
		const type = path.endsWith('.css') ? 'text/css' : 'text/javascript';
		return new Response('', { headers: { 'Content-Type': type } });
	};

	it('refuses a shell whose script the policy would block', async () => {
		env.fetch = answer("script-src 'self' 'sha256-of-the-release-before'") as typeof fetch;

		await expect(install(env)).rejects.toThrow('another build');
		expect([...store.stores.keys()]).toEqual([]);
	});

	it('keeps a shell whose script the policy allows', async () => {
		const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode('start()'));
		const hash = Buffer.from(digest).toString('base64');
		env.fetch = answer(`script-src 'self' 'sha256-${hash}'`) as typeof fetch;

		await install(env);
		expect([...store.stores.keys()]).toEqual(['spt-shell-1']);
	});
});
