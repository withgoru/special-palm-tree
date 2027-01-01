import { paraglideVitePlugin } from '@inlang/paraglide-js';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import Icons from 'unplugin-icons/vite';
import { defineConfig } from 'vitest/config';
import { buildLabel } from './build-label.ts';

export default defineConfig({
	define: { __BUILD_LABEL__: JSON.stringify(buildLabel()) },
	plugins: [
		paraglideVitePlugin({
			project: './project.inlang',
			outdir: './src/lib/paraglide',
			strategy: ['custom-preferred', 'baseLocale']
		}),
		tailwindcss(),
		Icons({ compiler: 'svelte' }),
		sveltekit({
			compilerOptions: {
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},
			// index.html is the prerendered landing page; other paths get the app shell.
			adapter: adapter({ fallback: '200.html' }),
			// Root-relative, so that resolve() gives the same paths while prerendering.
			paths: { relative: false }
		})
	],
	// Local development: the API of backend/ on the same origin, as in production.
	server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
	// Fonts stay files on this origin instead of data: URIs.
	build: { assetsInlineLimit: 0 },
	test: {
		projects: [
			{
				extends: true,
				test: {
					name: 'unit',
					include: ['src/**/*.test.ts', '*.test.ts'],
					exclude: ['**/node_modules/**', '**/*.dom.svelte.test.ts']
				}
			},
			// Components that are mounted and used: with the browser build of Svelte, in jsdom.
			{
				extends: true,
				resolve: { conditions: ['browser'] },
				test: { name: 'dom', environment: 'jsdom', include: ['src/**/*.dom.svelte.test.ts'] }
			}
		]
	}
});
