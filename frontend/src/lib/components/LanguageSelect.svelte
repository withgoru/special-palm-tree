<script lang="ts">
	import { pickLocale } from '#lib/i18n/locale.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';

	const languages = [
		{ locale: 'ko', name: '한국어' },
		{ locale: 'en', name: 'English' }
	] as const;

	/** save: stores the choice in the account first. False keeps the old language. */
	let { save }: { save?: (locale: 'ko' | 'en') => Promise<boolean> } = $props();

	let saving = $state(false);

	// Messages are not reactive, so the page is loaded again in the new language.
	async function choose(locale: 'ko' | 'en') {
		if (saving) return;
		const changed = locale !== getLocale();
		if (save) {
			saving = true;
			const saved = await save(locale);
			saving = false;
			if (!saved) return;
		}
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
