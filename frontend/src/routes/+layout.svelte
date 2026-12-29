<script lang="ts">
	import '../app.css';
	import '#lib/i18n/locale.js';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';

	let { children } = $props();

	const links = [
		{ route: '/', label: m.nav_items },
		{ route: '/feeds', label: m.nav_feeds },
		{ route: '/settings', label: m.nav_settings }
	] as const;

	document.documentElement.lang = getLocale();
</script>

<a
	href="#main"
	class="bg-card text-foreground sr-only z-20 rounded-lg focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:px-4 focus:py-2"
>
	{m.skip_to_content()}
</a>

<div class="flex min-h-dvh flex-col">
	<nav
		aria-label={m.nav_label()}
		class="bg-background wide:static wide:order-none sticky bottom-0 z-10 order-2 pr-[env(safe-area-inset-right,0px)] pb-[env(safe-area-inset-bottom,0px)] pl-[env(safe-area-inset-left,0px)] wide:pb-0"
	>
		<ul class="wide:justify-start wide:gap-4 wide:px-3 mx-auto flex w-full max-w-[45rem] flex-wrap">
			{#each links as { route, label } (route)}
				<li class="wide:flex-none flex-auto">
					<a
						href={resolve(route)}
						aria-current={page.url.pathname === resolve(route) ? 'page' : undefined}
						class="text-muted-foreground aria-[current=page]:text-foreground wide:min-h-11 flex min-h-14 min-w-11 items-center justify-center px-2 text-center aria-[current=page]:font-bold"
					>
						{label()}
					</a>
				</li>
			{/each}
		</ul>
	</nav>

	<main
		id="main"
		tabindex="-1"
		class="mx-auto w-full max-w-[45rem] flex-1 pt-4 pr-[max(1.25rem,env(safe-area-inset-right,0px))] pb-6 pl-[max(1.25rem,env(safe-area-inset-left,0px))]"
	>
		{@render children()}
	</main>
</div>
