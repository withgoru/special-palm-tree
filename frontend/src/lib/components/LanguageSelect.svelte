<script lang="ts">
	import { pickLocale } from '#lib/i18n/locale.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';

	const languages = [
		{ locale: 'ko', name: '한국어' },
		{ locale: 'en', name: 'English' }
	] as const;

	// Messages are not reactive, so the page is loaded again in the new language.
	function choose(locale: 'ko' | 'en') {
		const changed = locale !== getLocale();
		pickLocale(locale);
		if (changed) location.reload();
	}
</script>

<div role="group" aria-label={m.language_label()} class="flex flex-wrap gap-2">
	{#each languages as { locale, name } (locale)}
		<Button
			variant="ghost"
			lang={locale}
			aria-pressed={getLocale() === locale}
			class="text-muted-foreground aria-pressed:text-foreground aria-pressed:font-bold"
			onclick={() => choose(locale)}
		>
			{name}
		</Button>
	{/each}
</div>
