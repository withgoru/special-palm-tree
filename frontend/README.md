# frontend

SvelteKit static SPA (no SSR). `npm run dev`, `npm test`, `npm run build`.

## Sign-in

The login screen needs the public Turnstile site key at build time, `VITE_TURNSTILE_SITE_KEY`
(see `.env.example`). Without it the screen cannot request codes. `npm run dev` forwards `/api`
to the backend on port 8000.

## CSP

SvelteKit boots the app with an inline script whose content changes with every build.
`npm run build` runs `scripts/write-headers.js`, which hashes it and writes `build/_headers`
(design.md section 7). To keep this working:

- Deploy `build/` as it is, including `_headers`. Do not edit `index.html` after the build.
- Do not add another CSP elsewhere for static responses without the same hash.
- `npm run preview` does not apply `_headers`.
- API responses set their own headers in the backend.

## Messages

Texts live in `messages/ko.json` and `messages/en.json` (Paraglide JS). `npm test` fails when
their keys differ. `src/lib/paraglide/` is generated.

## Fonts

Bundled from npm and served from this origin. Licenses are in `static/licenses/`.
