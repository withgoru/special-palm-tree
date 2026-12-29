// Writes build/_headers, from which the deploy takes the CSP for Caddy. SvelteKit starts the app
// with an inline script whose content changes with every build, so its CSP hash is computed here.
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';

const html = readFileSync('build/index.html', 'utf8');
const hashes = [...html.matchAll(/<script(?![^>]*\ssrc=)[^>]*>([\s\S]*?)<\/script>/g)].map(
	([, script]) => `'sha256-${createHash('sha256').update(script).digest('base64')}'`
);
if (hashes.length === 0) throw new Error('No inline script found in build/index.html');

const turnstile = 'https://challenges.cloudflare.com';
const csp = [
	`script-src 'self' ${turnstile} ${hashes.join(' ')}`,
	`frame-src ${turnstile}`,
	"frame-ancestors 'none'",
	"object-src 'none'",
	"base-uri 'none'"
].join('; ');

writeFileSync(
	'build/_headers',
	`/*
  Content-Security-Policy: ${csp}
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
`
);
