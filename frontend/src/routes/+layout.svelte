<script lang="ts">
	/* global __BUILD_LABEL__ */
	import '../app.css';
	import '#lib/i18n/locale.js';
	import { onMount, tick } from 'svelte';
	import { browser } from '$app/env';
	import { afterNavigate, invalidateAll } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { adding } from '#lib/adding.svelte.js';
	import { pageView, startAnalytics } from '#lib/analytics.svelte.js';
	import ConsentBanner from '#lib/components/ConsentBanner.svelte';
	import Footer from '#lib/components/Footer.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { takeFocus } from '#lib/focus.js';
	import Warning from '~icons/iconoir/warning-triangle';
	import { m } from '#lib/paraglide/messages.js';
	import { closeExpiryNotice, watch } from '#lib/reader/store.js';
	import { getLocale } from '#lib/paraglide/runtime.js';

	let { children, data } = $props();

	const links = [
		{ route: '/posts', label: m.nav_items },
		{ route: '/links', label: m.nav_links },
		{ route: '/feeds', label: m.nav_feeds },
		{ route: '/reader', label: m.nav_reader },
		{ route: '/settings', label: m.nav_settings }
	] as const;

	// The landing and login pages have no menu.
	const bare = $derived(
		page.url.pathname === resolve('/') || page.url.pathname === resolve('/login')
	);
	const screen = $derived(links.find(({ route }) => page.url.pathname === resolve(route))?.label);
	// Of the screen that could not be read. An unknown address has no name of its own.
	const unreachableTitle = $derived(screen?.() ?? m.unreachable_title());
	let noticeClosed = $state(false);

	function closeNotice() {
		closeExpiryNotice();
		noticeClosed = true;
		// The pressed button is gone with the notice.
		document.getElementById('main')?.focus();
	}

	async function retry() {
		await invalidateAll();
		await tick();
		// The button is gone once the screen is there.
		if (!data.unreachable) takeFocus(document.getElementById('main'));
	}

	if (browser) document.documentElement.lang = getLocale();

	onMount(() => void startAnalytics(fetch));
	// The addresses on their way belong to one account.
	$effect(() => adding.of(data.account));
	onMount(() => watch((change) => adding.changed(change)));
	afterNavigate(() => pageView());
</script>

<svelte:head>
	{#if data.unreachable}
		<title>{unreachableTitle} · Snagfeed</title>
	{/if}
</svelte:head>

<a
	href="#main"
	class="bg-card text-foreground sr-only z-20 rounded-lg focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:px-4 focus:py-2"
>
	{m.skip_to_content()}
</a>

<div class="flex min-h-dvh flex-col">
	{#if !bare && (data.disconnected || data.unreadable)}
		<!-- user-flow.md section 4: on every screen. -->
		<div role="alert" class="bg-muted wide:order-none order-first px-5 py-2">
			<p class="mx-auto flex w-full max-w-[45rem] flex-wrap items-center gap-x-3">
				<span class="text-warning flex items-center gap-1">
					<Warning class="shrink-0" aria-hidden="true" />
					{data.unreadable ? m.webhook_unreadable() : m.webhook_broken()}
				</span>
				<a href={resolve('/settings')} class="text-primary flex min-h-11 items-center underline">
					{m.webhook_broken_link()}
				</a>
			</p>
		</div>
	{/if}
	{#if data.expired && !noticeClosed}
		<div role="status" class="bg-muted wide:order-none order-first px-5 py-2">
			<div class="mx-auto flex w-full max-w-[45rem] flex-wrap items-center gap-x-3">
				<p class="min-w-0 flex-1 basis-60">{m.reader_expired()}</p>
				<Button variant="outline" class="min-h-11" onclick={closeNotice}>{m.close()}</Button>
			</div>
		</div>
	{/if}
	<ConsentBanner />
	{#if !bare}
		<nav
			aria-label={m.nav_label()}
			class="bg-background wide:static wide:order-none sticky bottom-0 z-10 order-2 pr-[env(safe-area-inset-right,0px)] pb-[env(safe-area-inset-bottom,0px)] pl-[env(safe-area-inset-left,0px)] wide:pb-0"
		>
			<ul
				class="wide:justify-start wide:gap-4 wide:px-3 @container relative mx-auto flex w-full max-w-[45rem] flex-wrap"
			>
				{#if __BUILD_LABEL__}
					<!-- For telling which version is on screen. -->
					<!-- With large text it sits in the corner, so that it adds no row to the menu. -->
					<li
						class="text-muted-foreground wide:pl-0 flex items-center pl-2 text-xs @max-[15rem]:absolute @max-[15rem]:top-0 @max-[15rem]:left-0 @max-[15rem]:leading-none"
					>
						{__BUILD_LABEL__}
					</li>
				{/if}
				{#each links as { route, label } (route)}
					<li class="wide:flex-none flex-auto">
						<a
							href={resolve(route)}
							aria-current={page.url.pathname === resolve(route) ? 'page' : undefined}
							class="text-muted-foreground aria-[current=page]:text-foreground wide:min-h-11 wide:px-2 flex min-h-14 min-w-11 items-center justify-center px-1 text-center aria-[current=page]:font-bold"
						>
							{label()}
						</a>
					</li>
				{/each}
			</ul>
		</nav>
	{/if}

	<main
		id="main"
		tabindex="-1"
		class="mx-auto w-full max-w-[45rem] flex-1 pt-4 pr-[max(1.25rem,env(safe-area-inset-right,0px))] pb-6 pl-[max(1.25rem,env(safe-area-inset-left,0px))]"
	>
		{#if data.unreachable}
			<!-- No page is rendered, so its title and heading are given here. -->
			<h1>{unreachableTitle}</h1>
			<p class="mt-4" role="alert">{m.error_failed()}</p>
			<Button class="mt-4" onclick={retry}>{m.retry()}</Button>
			{#if data.offlineReader}
				<a
					href={resolve('/reader')}
					class="text-primary flex min-h-11 w-fit items-center underline"
				>
					{m.reader_offline_link()}
				</a>
			{/if}
		{:else}
			{@render children()}
		{/if}
	</main>
	<Footer />
</div>
