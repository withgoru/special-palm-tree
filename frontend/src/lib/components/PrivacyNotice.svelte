<script lang="ts">
	import { consent } from '#lib/analytics.svelte.js';
	import { m } from '#lib/paraglide/messages.js';

	const rows = $derived([
		{ term: m.privacy_items_term, text: m.privacy_items },
		{ term: m.privacy_purpose_term, text: m.privacy_purpose },
		{ term: m.privacy_retention_term, text: m.privacy_retention },
		{ term: m.privacy_processors_term, text: m.privacy_processors },
		{ term: m.privacy_reader_term, text: m.privacy_reader },
		{ term: m.privacy_deletion_term, text: m.privacy_deletion },
		...(consent.enabled ? [{ term: m.analytics_title, text: m.privacy_analytics }] : [])
	]);
</script>

<section aria-labelledby="privacy-title" class="text-muted-foreground text-sm">
	<h2 id="privacy-title" class="font-heading text-foreground font-semibold">{m.privacy_title()}</h2>
	<dl class="mt-2 flex flex-col gap-2">
		{#each rows as { term, text } (term)}
			<div>
				<dt class="text-foreground">{term()}</dt>
				<dd>{text()}</dd>
			</div>
		{/each}
	</dl>
</section>
