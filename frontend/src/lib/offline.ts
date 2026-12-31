/**
 * What the service worker (src/service-worker) does: it keeps the app shell and the build's scripts
 * and styles so that the app starts without a network. Nothing of /api is ever stored.
 */

export type Env = {
	fetch: typeof fetch;
	caches: CacheStorage;
	origin: string;
	/** Of this build: one cache for each. */
	version: string;
	/** `immutable` of $app/manifest, as paths from the root. */
	files: string[];
	/** The paths of the app's screens, which all start from the shell. */
	screens: string[];
};

const SHELL = '/200.html';
const SHELL_CACHES = 'spt-shell-';
/** Outlives releases; filled as fonts are used. */
const FONT_CACHE = 'spt-fonts';
/** How long a navigation waits for the network before the cached shell is used. */
export const NAVIGATION_TIMEOUT = 3000;
// Opens from the cache at once: it is for reading without a network, and on a slow one the wait
// above and the one for the session would add up.
const CACHED_FIRST = '/reader';

const TYPES = {
	html: /^text\/html\b/i,
	js: /^(text|application)\/javascript\b/i,
	css: /^text\/css\b/i
};

const isCode = (path: string) => /\.(js|css)$/.test(path);
const isFont = (path: string) => path.startsWith('/_app/immutable/') && /\.woff2?$/.test(path);

async function download(env: Env, path: string, type: RegExp) {
	// Revalidated: what the HTTP cache holds is not proof of what the server has.
	const response = await env.fetch(env.origin + path, { cache: 'no-cache' });
	const mime = response.headers.get('Content-Type') ?? '';
	if (response.status !== 200 || response.redirected || !type.test(mime)) {
		throw new Error(`Not cached: ${path} answered ${response.status} ${mime}`);
	}
	return { path, response };
}

/**
 * A deploy switches the files before the server reloads its headers. A shell kept in between
 * carries the CSP of the release before, which blocks its own inline script: a blank page offline.
 */
async function checkPolicy(shell: string, policy: string | null) {
	if (policy === null) return;
	// The same pattern as scripts/write-headers.js.
	for (const [, script] of shell.matchAll(/<script(?![^>]*\ssrc=)[^>]*>([\s\S]*?)<\/script>/g)) {
		const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(script));
		const hash = btoa(String.fromCharCode(...new Uint8Array(digest)));
		if (!policy.includes(`'sha256-${hash}'`)) throw new Error('The policy is of another build');
	}
}

/** All or nothing: a failure leaves the worker that was there before in charge. */
export async function install(env: Env) {
	const downloads = await Promise.all([
		download(env, SHELL, TYPES.html),
		...env.files
			.filter(isCode)
			.map((path) => download(env, path, path.endsWith('.js') ? TYPES.js : TYPES.css))
	]);
	// A release switched in between gives a shell that needs files of another build.
	const shell = await downloads[0].response.clone().text();
	for (const [path] of shell.matchAll(/\/_app\/immutable\/[^"']+\.(js|css)/g)) {
		if (!env.files.includes(path)) throw new Error(`The shell is of another build: ${path}`);
	}
	await checkPolicy(shell, downloads[0].response.headers.get('Content-Security-Policy'));
	const name = SHELL_CACHES + env.version;
	try {
		const cache = await env.caches.open(name);
		await Promise.all(downloads.map((d) => cache.put(env.origin + d.path, d.response)));
	} catch (error) {
		await env.caches.delete(name);
		throw error;
	}
}

/** Removes what earlier builds left. It runs once no page of theirs is open. */
export async function activate(env: Env) {
	for (const name of await env.caches.keys()) {
		if (name.startsWith(SHELL_CACHES) && name !== SHELL_CACHES + env.version) {
			await env.caches.delete(name);
		}
	}
	const fonts = await env.caches.open(FONT_CACHE);
	for (const request of await fonts.keys()) {
		if (!env.files.includes(new URL(request.url).pathname)) await fonts.delete(request);
	}
}

const stored = (env: Env, path: string, cacheName: string) =>
	env.caches.match(env.origin + path, { cacheName, ignoreVary: true });

/** The network first; the cached shell when it fails or takes too long. Nothing is stored. */
async function navigate(env: Env, request: Request) {
	// Past the HTTP cache: the server sends no max-age for HTML, so the cache may hand out the page
	// of another release, even without a network. "no-cache" did not prevent that in Chromium.
	const network = env.fetch(request, { cache: 'no-store' });
	let timer;
	const answered = await Promise.race([
		network.then(
			(response) => (response.status < 500 ? response : undefined),
			() => undefined
		),
		new Promise<undefined>((resolve) => (timer = setTimeout(resolve, NAVIGATION_TIMEOUT)))
	]);
	clearTimeout(timer);
	return answered ?? (await stored(env, SHELL, SHELL_CACHES + env.version)) ?? network;
}

async function font(env: Env, request: Request, path: string, keep: (p: Promise<unknown>) => void) {
	const cached = await stored(env, path, FONT_CACHE);
	if (cached) return cached;
	const response = await env.fetch(request);
	if (response.status === 200 && response.headers.get('Content-Type')?.startsWith('font/')) {
		const copy = response.clone();
		keep(
			env.caches
				.open(FONT_CACHE)
				.then((cache) => cache.put(env.origin + path, copy))
				// No room: the font is fetched again next time.
				.catch(() => {})
		);
	}
	return response;
}

/**
 * The answer to a request, or undefined to leave it to the browser: other origins, /api, /health,
 * the landing page and everything else not listed here.
 */
export function respond(env: Env, request: Request, keep: (p: Promise<unknown>) => void) {
	const url = new URL(request.url);
	if (request.method !== 'GET' || url.origin !== env.origin) return;
	if (request.mode === 'navigate') {
		const path = url.pathname.replace(/(?<=.)\/$/, '');
		if (!env.screens.includes(path)) return;
		if (path === CACHED_FIRST) {
			return stored(env, SHELL, SHELL_CACHES + env.version).then(
				(shell) => shell ?? env.fetch(request)
			);
		}
		return navigate(env, request);
	}
	const path = url.pathname;
	if (isFont(path)) return font(env, request, path, keep);
	if (isCode(path) && env.files.includes(path)) {
		return stored(env, path, SHELL_CACHES + env.version).then(
			(cached) => cached ?? env.fetch(request)
		);
	}
}
