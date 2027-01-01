<!-- What is kept on this device: the list, and with ?item= one article. Opens without the server. -->
<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { goto, invalidateAll } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { track } from '#lib/analytics.svelte.js';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import ReaderAdd from '#lib/components/ReaderAdd.svelte';
	import ReaderArticle from '#lib/components/ReaderArticle.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { timeText } from '#lib/feeds.js';
	import { webUrl } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import {
		getArticle,
		listArticles,
		MAX_ARTICLES,
		removeArticles,
		soon,
		type Stored,
		watch
	} from '#lib/reader/store.js';
	import Trash from '~icons/iconoir/trash';

	// From the layout: the account the server named, or the last one when it gives no answer, and
	// whether it gave none.
	let { data }: { data?: { account?: string; offlineReader?: boolean } } = $props();

	let connected = $state(true);
	// A link was added above: "nothing is kept" below it would read as a failure.
	let added = $state(false);
	const offline = $derived(!connected || !!data?.offlineReader);

	// Undefined while it is read. Of one article or of all, as the address says.
	let articles = $state<Stored[]>();
	let article = $state<Stored | null>();
	let notice = $state('');
	let failed = $state(false);
	/** What the dialog asks about: one article, or all of them. */
	let asked = $state<Stored | 'all'>();
	let heading = $state<HTMLHeadingElement>();
	let opener: HTMLElement | null = null;
	let now = $state(Date.now());
	// The article that was counted as opened.
	let opened = '';

	// An id of this device, never the address of the article.
	const item = $derived(page.url?.searchParams.get('item') ?? null);
	const size = $derived.by(() => {
		const bytes = new Blob((articles ?? []).map((each) => JSON.stringify(each))).size;
		const megabytes = bytes / 1_000_000;
		return new Intl.NumberFormat(getLocale(), {
			style: 'unit',
			unit: 'megabyte',
			maximumFractionDigits: 1
		}).format(megabytes && Math.max(0.1, megabytes));
	});
	const address = (id: string) => `${resolve('/reader')}?item=${encodeURIComponent(id)}`;

	// Changes with every reading, so that a late answer for an older one is dropped.
	let generation = 0;

	async function read(account: string | undefined, id: string | null) {
		const seen = ++generation;
		if (id === null) {
			const found = await soon(async () => (account ? listArticles(account) : []), 2000);
			if (seen !== generation) return;
			articles = found ?? [];
			article = undefined;
		} else {
			const found = await soon(async () => account && getArticle(account, id), 2000);
			if (seen !== generation) return;
			article = found || null;
			articles = undefined;
			if (article && opened !== article.id) {
				opened = article.id;
				track('reader_open');
			}
		}
		now = Date.now();
	}

	$effect(() => {
		const account = data?.account;
		const id = item;
		articles = article = undefined;
		failed = false;
		asked = undefined;
		// "Deleted" stays on the list it was said on, not under the next article's title.
		if (id !== null) notice = '';
		void read(account, id);
	});

	onMount(() => {
		const follow = () => {
			connected = navigator.onLine;
			// The server gave no answer when the screen was opened: ask again.
			if (connected && data?.offlineReader) void invalidateAll();
		};
		connected = navigator.onLine;
		addEventListener('online', follow);
		addEventListener('offline', follow);
		return () => {
			removeEventListener('online', follow);
			removeEventListener('offline', follow);
		};
	});

	onMount(() =>
		watch((change) => {
			// Signed out or another account, maybe in another tab: nothing stays on the screen.
			if (change.account !== undefined && change.account !== data?.account) {
				generation++;
				asked = undefined;
				if (item === null) articles = [];
				else article = null;
			} else void read(data?.account, item);
		})
	);

	function ask(what: Stored | 'all', button: HTMLElement) {
		asked = what;
		opener = button;
		notice = '';
		failed = false;
	}

	async function remove() {
		const what = asked;
		const account = data?.account;
		asked = undefined;
		if (!what || !account) return;
		const inArticle = item !== null;
		try {
			await removeArticles(account, what === 'all' ? undefined : what.url);
		} catch {
			failed = true;
			return;
		}
		if (inArticle) await goto(resolve('/reader'));
		else await read(account, null);
		notice = m.reader_deleted();
		await tick();
		heading?.focus();
	}
</script>

<svelte:head>
	<!-- Not the article's title: the statistics read this one. -->
	<title>{m.nav_reader()} · special-palm-tree</title>
</svelte:head>

{#if item === null}
	<div class="flex flex-wrap items-center justify-between gap-2">
		<h1 bind:this={heading} tabindex="-1">{m.nav_reader()}</h1>
		{#if articles?.length}
			<Button variant="outline" class="min-h-11" onclick={(e) => ask('all', e.currentTarget)}>
				{m.reader_delete_all()}
			</Button>
		{/if}
	</div>
{:else}
	<a href={resolve('/reader')} class="text-primary flex min-h-11 w-fit items-center underline">
		{m.reader_back()}
	</a>
	<h1 bind:this={heading} tabindex="-1" class="[overflow-wrap:anywhere]">
		{article ? article.title || article.url : m.nav_reader()}
	</h1>
{/if}

<!-- Hidden beside an article, not removed: what was added stays for the way back. -->
<div hidden={item !== null}>
	<ReaderAdd
		account={data?.account}
		{offline}
		bind:listed={added}
		onretry={connected && data?.offlineReader ? invalidateAll : undefined}
	/>
</div>

<p class="text-muted-foreground text-sm" role="status">{notice}</p>
{#if failed}
	<p class="text-destructive text-sm" role="alert">{m.error_failed()}</p>
{/if}

{#if item !== null}
	{#if article === null}
		<p class="mt-4">{m.reader_missing()}</p>
	{:else if article}
		<div class="flex flex-wrap items-center gap-x-3">
			{#if article.source}
				<p class="text-muted-foreground text-sm [overflow-wrap:anywhere]">
					<bdi>{article.source}</bdi>
				</p>
			{/if}
			{#if webUrl(article.url)}
				<!-- A feed's own address, not a route of this app. -->
				<!-- eslint-disable svelte/no-navigation-without-resolve -->
				<a
					href={webUrl(article.url)}
					target="_blank"
					rel="noopener noreferrer"
					class="text-primary flex min-h-11 items-center underline"
				>
					{m.reader_original()}
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			{/if}
			<Button
				variant="ghost"
				size="icon-lg"
				class="text-muted-foreground ml-auto min-h-11 min-w-11"
				aria-label={m.reader_delete({ title: article.title || article.url })}
				title={m.reader_delete({ title: article.title || article.url })}
				onclick={(e) => article && ask(article, e.currentTarget as HTMLElement)}
			>
				<Trash class="size-5" aria-hidden="true" />
			</Button>
		</div>
		<ReaderArticle {article} />
	{/if}
{:else if articles?.length === 0}
	{#if !added}
		<p class="mt-4">{m.reader_empty()}</p>
		<p class="text-muted-foreground mt-2">{m.reader_hint()}</p>
	{/if}
{:else if articles}
	<p class="text-muted-foreground text-sm">
		{m.reader_usage({ count: articles.length, limit: MAX_ARTICLES, size })}
	</p>
	{#if articles.length >= MAX_ARTICLES}
		<p class="text-warning">{m.reader_full()}</p>
	{/if}
	<ul class="mt-4 flex flex-col gap-1">
		{#each articles as each (each.id)}
			<li class="flex min-h-14 flex-wrap items-start gap-2 py-1">
				<!-- eslint-disable svelte/no-navigation-without-resolve -- built with resolve() -->
				<a href={address(each.id)} class="block min-w-0 flex-1 basis-36 [overflow-wrap:anywhere]">
					<bdi class="font-heading block text-[0.9375rem] font-semibold">
						{each.title || each.url}
					</bdi>
					<span class="text-muted-foreground block text-sm">
						{#if each.source}<bdi>{each.source}</bdi> ·
						{/if}
						{timeText(each.saved_at / 1000, now, getLocale())}
					</span>
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
				<Button
					variant="ghost"
					size="icon-lg"
					class="text-muted-foreground -mr-3 ml-auto min-h-11 min-w-11"
					aria-label={m.reader_delete({ title: each.title || each.url })}
					title={m.reader_delete({ title: each.title || each.url })}
					onclick={(e) => ask(each, e.currentTarget as HTMLElement)}
				>
					<Trash class="size-5" aria-hidden="true" />
				</Button>
			</li>
		{/each}
	</ul>
{/if}

<ConfirmDialog
	open={asked !== undefined}
	title={asked === 'all' ? m.reader_delete_all_title() : m.reader_delete_title()}
	description={m.reader_delete_body()}
	action={asked === 'all' ? m.reader_delete_all() : m.item_delete_action()}
	onconfirm={remove}
	oncancel={() => (asked = undefined)}
	onclosed={() => (opener?.isConnected ? opener : heading)?.focus()}
/>
