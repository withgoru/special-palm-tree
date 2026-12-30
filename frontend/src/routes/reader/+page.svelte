<!-- What is kept on this device; opens without the server. Reading and adding come with the
     reader screen (#74). -->
<script lang="ts">
	import { m } from '#lib/paraglide/messages.js';
	import { listArticles, soon, type Stored } from '#lib/reader/store.js';

	// From the layout: the account the server named, or the last one when it gives no answer.
	let { data }: { data?: { account?: string } } = $props();

	let articles = $state<Stored[]>();

	$effect(() => {
		const account = data?.account;
		articles = undefined;
		void soon(async () => (account ? listArticles(account) : []), 2000).then((found) => {
			if (account === data?.account) articles = found ?? [];
		});
	});
</script>

<svelte:head>
	<title>{m.nav_reader()} · special-palm-tree</title>
</svelte:head>

<h1>{m.nav_reader()}</h1>

{#if articles?.length === 0}
	<p class="mt-4">{m.reader_empty()}</p>
{:else if articles}
	<ul class="mt-4">
		{#each articles as article (article.id)}
			<li class="py-2 break-words">
				<p class="font-heading font-semibold">{article.title || article.url}</p>
				{#if article.source}
					<p class="text-muted-foreground text-sm">{article.source}</p>
				{/if}
			</li>
		{/each}
	</ul>
{/if}
