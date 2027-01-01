<!--
	Two tabs (?tab=): the saved addresses, and what is kept on this device, which opens without the
	server. With ?item= one kept article.
-->
<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { Tabs } from 'bits-ui';
	import { goto, invalidateAll } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { track } from '#lib/analytics.svelte.js';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import ReaderLinks from '#lib/components/ReaderLinks.svelte';
	import ReaderArticle from '#lib/components/ReaderArticle.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { timeText } from '#lib/feeds.js';
	import { webUrl } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { articleQuery } from '#lib/reader/path.js';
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
	// Without a tab in the address: what can be used as the screen opens. A network lost later
	// does not take the screen away.
	const openedOffline =
		untrack(() => !!data?.offlineReader) || globalThis.navigator?.onLine === false;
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
	const asTab = $derived(page.url?.searchParams.get('tab'));
	const tab = $derived(
		asTab === 'addresses' || asTab === 'offline' ? asTab : openedOffline ? 'offline' : 'addresses'
	);
	// A new object of the same account must not read everything again.
	const account = $derived(data?.account);
	const size = $derived.by(() => {
		const bytes = new Blob((articles ?? []).map((each) => JSON.stringify(each))).size;
		const megabytes = bytes / 1_000_000;
		return new Intl.NumberFormat(getLocale(), {
			style: 'unit',
			unit: 'megabyte',
			maximumFractionDigits: 1
		}).format(megabytes && Math.max(0.1, megabytes));
	});
	const address = (id: string) => `${resolve('/reader')}${articleQuery(id, 'offline')}`;
	// From an article back to the tab it was opened from.
	const back = $derived(asTab ? `${resolve('/reader')}?tab=${tab}` : resolve('/reader'));

	function choose(value: string) {
		notice = '';
		failed = false;
		// Replaced: "back" leaves the screen, and from an article returns to its tab.
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- built with resolve()
		void goto(`${resolve('/reader')}?tab=${value}`, {
			replace: true,
			reset: false
		});
	}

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
		const of = account;
		const id = item;
		articles = article = undefined;
		failed = false;
		asked = undefined;
		// "Deleted" stays on the list it was said on, not under the next article's title.
		if (id !== null) notice = '';
		void read(of, id);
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
		// eslint-disable-next-line svelte/no-navigation-without-resolve -- built with resolve()
		if (inArticle) await goto(back);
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

{#snippet kept()}
	{#if articles?.length === 0}
		<p class="mt-4">{m.reader_empty()}</p>
		<p class="text-muted-foreground mt-2">{m.reader_hint()}</p>
	{:else if articles}
		<div class="flex flex-wrap items-center justify-between gap-2">
			<p class="text-muted-foreground text-sm">
				{m.reader_usage({ count: articles.length, limit: MAX_ARTICLES, size })}
			</p>
			<Button variant="outline" class="min-h-11" onclick={(e) => ask('all', e.currentTarget)}>
				{m.reader_delete_all()}
			</Button>
		</div>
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
{/snippet}

{#if item === null}
	<h1 bind:this={heading} tabindex="-1">{m.nav_reader()}</h1>
{:else}
	<!-- eslint-disable-next-line svelte/no-navigation-without-resolve -- built with resolve() -->
	<a href={back} class="text-primary flex min-h-11 w-fit items-center underline">
		{m.reader_back()}
	</a>
	<h1 bind:this={heading} tabindex="-1" class="[overflow-wrap:anywhere]">
		{article ? article.title || article.url : m.nav_reader()}
	</h1>
{/if}

<p class="text-muted-foreground text-sm" role="status">{notice}</p>
{#if failed}
	<p class="text-destructive text-sm" role="alert">{m.error_failed()}</p>
{/if}

<!-- Hidden beside an article, not removed: what was typed and read stays for the way back. -->
<div hidden={item !== null}>
	<Tabs.Root value={tab} onValueChange={choose}>
		<Tabs.List aria-label={m.reader_tabs_label()} class="-ml-2 flex flex-wrap">
			{#each ['addresses', 'offline'] as value (value)}
				<Tabs.Trigger
					{value}
					class="text-muted-foreground data-[state=active]:text-foreground min-h-11 min-w-11 px-2 data-[state=active]:font-bold"
				>
					{#if value === 'addresses'}
						{m.reader_tab_addresses()}
					{:else}
						{m.reader_tab_offline()}{articles?.length ? ` ${articles.length}` : ''}
					{/if}
				</Tabs.Trigger>
			{/each}
		</Tabs.List>
		<Tabs.Content value="addresses">
			<ReaderLinks
				{account}
				{offline}
				onretry={connected && data?.offlineReader ? invalidateAll : undefined}
			/>
		</Tabs.Content>
		<Tabs.Content value="offline">
			{#if item === null}{@render kept()}{/if}
		</Tabs.Content>
	</Tabs.Root>
</div>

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
