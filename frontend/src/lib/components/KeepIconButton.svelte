<!--
	"Keep in Reader" of a link, as an icon beside its trash icon: download, then a check that opens
	the article.
-->
<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';
	import Check from '~icons/iconoir/check';
	import Download from '~icons/iconoir/download';
	import SystemRestart from '~icons/iconoir/system-restart';

	let {
		title,
		kept,
		keeping,
		pendingId,
		onpress,
		class: className
	}: {
		/** Of the link. */
		title: string;
		kept: boolean;
		keeping: boolean;
		/** Set while the page is not read yet: the id of the text that says so. */
		pendingId?: string;
		onpress: () => void;
		class?: string;
	} = $props();

	const waiting = $derived(pendingId !== undefined && !kept);
	const name = $derived(
		keeping
			? m.reader_keeping_of({ title })
			: kept
				? m.reader_read_of({ title })
				: m.reader_keep_of({ title })
	);
</script>

<!-- One button in every state, so that it keeps the focus. Not dimmed while it is busy. -->
<Button
	variant="ghost"
	size="icon-lg"
	class={['text-primary relative z-10 min-h-11 min-w-11', waiting && 'opacity-50', className]}
	aria-label={name}
	title={kept && !keeping ? m.reader_kept_tooltip() : name}
	aria-disabled={keeping || waiting}
	aria-describedby={pendingId}
	onclick={() => !keeping && !waiting && onpress()}
>
	{#if keeping}
		<SystemRestart class="size-5 motion-safe:animate-spin" aria-hidden="true" />
	{:else if kept}
		<Check class="size-5" aria-hidden="true" />
	{:else}
		<Download class="size-5" aria-hidden="true" />
	{/if}
</Button>
