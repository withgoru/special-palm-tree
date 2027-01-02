<script lang="ts">
	import { onMount } from 'svelte';
	import { resolve } from '$app/paths';
	import logoDark from '#lib/assets/logo-dark.svg';
	import logoLight from '#lib/assets/logo-light.svg';
	import { consent } from '#lib/analytics.svelte.js';
	import AnalyticsSetting from '#lib/components/AnalyticsSetting.svelte';
	import LanguageSelect from '#lib/components/LanguageSelect.svelte';
	import PrivacyNotice from '#lib/components/PrivacyNotice.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';

	const features = [
		{ title: m.feature_reader_title, text: m.feature_reader },
		{ title: m.feature_feed_title, text: m.feature_feed },
		{ title: m.feature_discord_title, text: m.feature_discord },
		{ title: m.feature_save_title, text: m.feature_save },
		{ title: m.feature_language_title, text: m.feature_language }
	];

	// The language buttons do nothing without JavaScript, so the static page leaves them out.
	let mounted = $state(false);
	onMount(() => {
		mounted = true;
	});
</script>

<svelte:head>
	<title>{m.landing_title()} · Snagfeed</title>
	<meta name="description" content={m.login_intro()} />
</svelte:head>

<div class="flex flex-col gap-8">
	<header class="flex flex-col items-start gap-3">
		<h1>
			<picture>
				<source media="(prefers-color-scheme: dark)" srcset={logoDark} />
				<img src={logoLight} alt="Snagfeed" width="280" height="68" class="h-auto max-w-full" />
			</picture>
		</h1>
		<p>{m.login_intro()}</p>
		<Button href={resolve('/login')} class="min-h-11 min-w-28 px-4 text-base">
			{m.login_title()}
		</Button>
		<p class="text-muted-foreground text-sm">{m.invite_note()}</p>
	</header>

	<section aria-labelledby="features-title">
		<h2 id="features-title" class="font-heading font-semibold">{m.features_title()}</h2>
		<ul class="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
			{#each features as { title, text } (title)}
				<li
					class="bg-card border-border rounded-lg border p-4 [overflow-wrap:anywhere] sm:first:col-span-2"
				>
					<h3 class="font-semibold">{title()}</h3>
					<p class="text-muted-foreground mt-1 text-sm">{text()}</p>
				</li>
			{/each}
		</ul>
	</section>

	<PrivacyNotice />
	<!-- Who agreed here must be able to take it back here. -->
	{#if consent.enabled}
		<AnalyticsSetting />
	{/if}
	{#if mounted}
		<LanguageSelect />
	{/if}
</div>
