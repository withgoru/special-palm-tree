<!-- Temporary, not in the menu (issue #70): the Owner checks real pages here (#71). To be
     removed with the reader screen (#74). -->
<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import { type Item, listItems, webUrl } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import type { Article } from '#lib/reader/extract.js';
	import { fetchPage } from '#lib/reader/page.js';

	let items = $state<Item[]>([]);
	let cursor = $state<string | null>(null);
	let loading = $state(true);
	let failed = $state(false);
	let running = $state<number>();
	let chosen = $state<Item>();
	let article = $state<Article>();
	let summary = $state('');
	let problem = $state('');

	async function load() {
		loading = true;
		failed = false;
		const answer = await listItems(fetch, 'all', undefined, cursor ?? undefined);
		loading = false;
		if (!answer.ok) {
			if (answer.error === 'unauthorized') void goto(resolve('/login'));
			else failed = true;
			return;
		}
		items = [...items, ...answer.data.items.filter((item) => item.url)];
		cursor = answer.data.next_cursor;
	}

	async function run(item: Item) {
		running = item.id;
		chosen = item;
		article = undefined;
		summary = problem = '';
		const start = performance.now();
		try {
			const page = await fetchPage(fetch, item.id);
			if (!page.ok) {
				if (page.error === 'unauthorized') void goto(resolve('/login'));
				else problem = m.reader_test_error({ code: page.error || 'network' });
				return;
			}
			const fetched = performance.now();
			// Loaded only here: it carries Readability.
			const { extract, ExtractError } = await import('#lib/reader/extract.js');
			try {
				article = extract(page.bytes, page.charset);
			} catch (error) {
				if (!(error instanceof ExtractError)) throw error;
				problem = m.reader_test_error({ code: error.code });
				return;
			}
			summary = m.reader_test_result({
				blocks: article.blocks.length,
				chars: article.blocks.reduce((sum, block) => sum + block.text.length, 0),
				ms: Math.round(performance.now() - fetched),
				fetch: Math.round(fetched - start)
			});
		} catch {
			problem = m.error_failed();
		} finally {
			running = undefined;
		}
	}

	onMount(() => void load());
</script>

<svelte:head>
	<title>{m.reader_test_title()} · special-palm-tree</title>
</svelte:head>

<h1>{m.reader_test_title()}</h1>
<p class="text-muted-foreground mt-2">{m.reader_test_intro()}</p>

<div role="status" class="mt-4">
	{#if chosen && (summary || problem)}
		<p class="break-words font-bold">{chosen.title}</p>
		<p>{summary || problem}</p>
	{/if}
</div>
{#if chosen && (article || problem) && webUrl(chosen.url)}
	<!-- A feed's own address, not a route of this app. -->
	<!-- eslint-disable svelte/no-navigation-without-resolve -->
	<a
		href={webUrl(chosen.url)}
		target="_blank"
		rel="noopener noreferrer"
		class="text-primary break-all underline"
	>
		{chosen.url}
	</a>
	<!-- eslint-enable svelte/no-navigation-without-resolve -->
{/if}
{#if article}
	<article
		class="border-border mt-3 max-h-[60dvh] space-y-3 overflow-y-auto rounded-lg border p-3 break-words"
		tabindex="-1"
	>
		<p class="font-bold">{article.title}</p>
		{#if article.truncated}<p>{m.reader_test_cut()}</p>{/if}
		{#each article.blocks as block, index (index)}
			{#if block.kind === 'h'}
				<p class="font-bold">{block.text}</p>
			{:else if block.kind === 'li'}
				<p class="pl-4 whitespace-pre-line">• {block.text}</p>
			{:else if block.kind === 'quote'}
				<p class="border-border border-l-2 pl-3 whitespace-pre-line">{block.text}</p>
			{:else if block.kind === 'pre'}
				<pre class="overflow-x-auto">{block.text}</pre>
			{:else}
				<p class="whitespace-pre-line">{block.text}</p>
			{/if}
		{/each}
	</article>
{/if}

<ul class="mt-4">
	{#each items as item (item.id)}
		<li class="border-border flex items-center gap-3 border-b py-2">
			<span class="min-w-0 flex-1 break-words">{item.title || item.url}</span>
			<Button variant="outline" disabled={running !== undefined} onclick={() => run(item)}>
				{m.reader_test_run()}
			</Button>
		</li>
	{/each}
</ul>
{#if failed}
	<p class="mt-4" role="alert">{m.error_failed()}</p>
	<Button class="mt-4" onclick={load}>{m.retry()}</Button>
{:else if cursor && !loading}
	<Button class="mt-4" variant="outline" onclick={load}>{m.load_more()}</Button>
{:else if !loading && items.length === 0}
	<p class="mt-4">{m.reader_test_empty()}</p>
{/if}
