import { paraglideVitePlugin } from '@inlang/paraglide-js';
import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import Icons from 'unplugin-icons/vite';
import { defineConfig } from 'vitest/config';

export default defineConfig({
	plugins: [
		paraglideVitePlugin({
			project: './project.inlang',
			outdir: './src/lib/paraglide',
			strategy: ['localStorage', 'custom-browserLanguage', 'baseLocale']
		}),
		tailwindcss(),
		Icons({ compiler: 'svelte' }),
		sveltekit({
			compilerOptions: {
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},
			adapter: adapter({ fallback: 'index.html' })
		})
	],
	// Local development: the API of backend/ on the same origin, as in production.
	server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
	// Fonts stay files on this origin instead of data: URIs.
	build: { assetsInlineLimit: 0 },
	test: {
		include: ['src/**/*.test.ts']
	}
});
