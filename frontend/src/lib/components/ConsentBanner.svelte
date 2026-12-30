<!-- Asks before anything is measured. In the flow of the page, so that it covers nothing. -->
<script lang="ts">
	import { choose, type Choice, consent } from '#lib/analytics.svelte.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';

	const answers = [
		{ choice: 'granted', label: m.consent_accept },
		{ choice: 'denied', label: m.consent_reject }
	] as const;

	function answer(choice: Choice) {
		choose(choice);
		// The pressed button is gone with the banner.
		document.getElementById('main')?.focus();
	}
</script>

{#if consent.enabled && !consent.choice}
	<section aria-labelledby="consent-title" class="bg-muted wide:order-none order-first px-5 py-3">
		<div class="mx-auto flex w-full max-w-[45rem] flex-col gap-2">
			<h2 id="consent-title" class="font-heading font-semibold">{m.analytics_title()}</h2>
			<p class="text-sm">{m.consent_body()}</p>
			<div class="flex flex-wrap gap-2">
				{#each answers as { choice, label } (choice)}
					<Button
						variant="outline"
						class="min-h-11 max-w-full min-w-28 flex-1 whitespace-normal sm:flex-none"
						onclick={() => answer(choice)}
					>
						{label()}
					</Button>
				{/each}
			</div>
		</div>
	</section>
{/if}
