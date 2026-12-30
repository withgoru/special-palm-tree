// The offline shell of the app (design.md section 7). SvelteKit registers this file. A new one
// takes over only after every page of the app is closed: there is no skipWaiting here.
// To remove it from browsers, see "service worker 해제" in docs/operations.md.
import { dev, version } from '$app/env';
import { immutable, routes } from '$app/manifest';
import { activate, install, respond, type Env } from '../lib/offline.js';

declare const self: ServiceWorkerGlobalScope;

const env: Env = {
	fetch: (input, init) => fetch(input, init),
	caches,
	origin: self.location.origin,
	version,
	files: immutable.map(({ path }) => `/${path}`),
	// "/" is the prerendered landing page, not a screen of the shell.
	screens: routes.filter((route) => route.page && route.id !== '/').map((route) => route.id)
};

// `npm run dev` has no build to keep.
if (!dev) {
	self.addEventListener('install', (event) => event.waitUntil(install(env)));
	self.addEventListener('activate', (event) => event.waitUntil(activate(env)));
	self.addEventListener('fetch', (event) => {
		const response = respond(env, event.request, (work) => event.waitUntil(work));
		if (response) event.respondWith(response);
	});
}
