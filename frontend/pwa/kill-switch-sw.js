// The worker that removes the app's service worker: it drops every cache and unregisters itself.
// Not part of a build as it lies here. See "service worker 해제" in docs/operations.md.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => {
	event.waitUntil(
		(async () => {
			for (const name of await caches.keys()) await caches.delete(name);
			await self.registration.unregister();
		})()
	);
});
