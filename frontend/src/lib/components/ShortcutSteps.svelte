<!-- How to build the Shortcut by hand. Checked once on an English iPhone (docs/operations.md). -->
<script lang="ts">
	import type { Snippet } from 'svelte';
	import { m } from '#lib/paraglide/messages.js';

	let { address }: { address: Snippet } = $props();

	const steps = [
		m.shortcut_step_new,
		m.shortcut_step_share,
		m.shortcut_step_urls,
		m.shortcut_step_request,
		m.shortcut_step_header,
		m.shortcut_step_body,
		m.shortcut_step_notify,
		m.shortcut_step_share_use
	];
</script>

<p class="text-muted-foreground text-sm">{m.shortcut_guide_note()}</p>
{@render address()}
<ol class="mt-3 flex list-decimal flex-col gap-2 pl-5 text-sm [overflow-wrap:anywhere]">
	{#each steps as step (step)}
		<li>{step()}</li>
	{/each}
</ol>
