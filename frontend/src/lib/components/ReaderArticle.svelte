<!-- A kept article (design-system.md section 5). Its texts come from the page of another site:
     never HTML. -->
<script lang="ts">
	import type { Block } from '#lib/reader/extract.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { Stored } from '#lib/reader/store.js';

	let { article }: { article: Stored } = $props();

	// Items that follow one another make one list.
	const groups = $derived.by(() => {
		const groups: Block[][] = [];
		for (const block of article.blocks) {
			const last = groups.at(-1);
			if (block.kind === 'li' && last?.[0].kind === 'li') last.push(block);
			else groups.push([block]);
		}
		return groups;
	});

	// Only a deterrent against copying (issue #74): developer tools get around it. Screen
	// readers, the keyboard and scrolling are not touched.
	const refuse = (event: Event) => event.preventDefault();
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div
	class="mt-4 flex flex-col gap-3 [overflow-wrap:anywhere] select-none [-webkit-touch-callout:none] print:hidden"
	dir="auto"
	oncopy={refuse}
	oncut={refuse}
	oncontextmenu={refuse}
	ondragstart={refuse}
>
	{#each groups as group, index (index)}
		{#if group[0].kind === 'li'}
			<ul class="list-disc pl-5">
				{#each group as block, at (at)}
					<li class="whitespace-pre-line">{block.text}</li>
				{/each}
			</ul>
		{:else if group[0].kind === 'h'}
			<h2 class="font-heading font-bold">{group[0].text}</h2>
		{:else if group[0].kind === 'quote'}
			<blockquote class="border-border border-l-2 pl-3 whitespace-pre-line">
				{group[0].text}
			</blockquote>
		{:else if group[0].kind === 'pre'}
			<pre class="whitespace-pre-wrap">{group[0].text}</pre>
		{:else}
			<p class="whitespace-pre-line">{group[0].text}</p>
		{/if}
	{/each}
	{#if article.truncated}<p class="text-muted-foreground">{m.reader_cut()}</p>{/if}
</div>
