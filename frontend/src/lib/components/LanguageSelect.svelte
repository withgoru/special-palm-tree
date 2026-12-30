<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale, setLocale } from '#lib/paraglide/runtime.js';

	const languages = [
		{ locale: 'ko', name: '한국어' },
		{ locale: 'en', name: 'English' }
	] as const;
</script>

<div role="group" aria-label={m.language_label()} class="flex flex-wrap gap-2">
	{#each languages as { locale, name } (locale)}
		<!-- setLocale stores the choice and reloads the page. -->
		<Button
			variant="ghost"
			lang={locale}
			aria-pressed={getLocale() === locale}
			class="text-muted-foreground aria-pressed:text-foreground aria-pressed:font-bold"
			onclick={() => getLocale() !== locale && setLocale(locale)}
		>
			{name}
		</Button>
	{/each}
</div>
