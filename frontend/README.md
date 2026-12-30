# frontend

SvelteKit static SPA (no server). Only the landing page `/` is prerendered (`src/routes/+page.ts`);
it is written to `build/index.html`, and the app shell for every other path to `build/200.html`,
which the server must serve for paths without a file. `npm run dev`, `npm test`, `npm run build`.

## Sign-in

The login screen needs the public Turnstile site key at build time, `VITE_TURNSTILE_SITE_KEY`
(see `.env.example`). Without it the screen cannot request codes. `npm run dev` forwards `/api`
to the backend on port 8000.

## Offline shell

`src/service-worker/` (logic in `src/lib/offline.ts`) is registered by SvelteKit. Under
`npm run dev` it does nothing. To try it, serve `build/` with the server of
`deploy/Caddyfile`. `pwa/` holds the icon source and the worker that removes the service worker
(docs/operations.md, "service worker 해제").

## CSP

SvelteKit boots the app with an inline script whose content changes with every build.
`src/app.html` has one more, which sends signed-in browsers from `/` to `/posts`.
`npm run build` runs `scripts/write-headers.js`, which hashes those of `index.html` and `200.html`
and writes `build/_headers`
(design.md section 7). To keep this working:

- Deploy `build/` as it is, including `_headers`. Do not edit the HTML files after the build.
- Do not add another CSP elsewhere for static responses without the same hash.
- `npm run preview` does not apply `_headers`.
- API responses set their own headers in the backend.

## Messages

Texts live in `messages/ko.json` and `messages/en.json` (Paraglide JS). `npm test` fails when
their keys differ. `src/lib/paraglide/` is generated.

## Fonts

Bundled from npm and served from this origin. Licenses are in `static/licenses/`.

## Third-party code

The reader extracts text in the browser with
[@mozilla/readability](https://github.com/mozilla/readability) (Apache-2.0, `static/licenses/`).
