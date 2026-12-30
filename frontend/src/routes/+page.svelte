<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { Tabs } from 'bits-ui';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import ItemRow from '#lib/components/ItemRow.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { type Feed, listFeeds, problemText } from '#lib/feeds.js';
	import {
		byDay,
		type Filter,
		type Item,
		type ItemPage,
		listItems,
		markAllRead,
		setRead
	} from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import DoubleCheck from '~icons/iconoir/double-check';

	/** How often an empty list is read again while a feed is still being processed. */
	const POLL_MS = 10_000;

	const filters = [
		{ value: 'unread', label: m.filter_unread },
		{ value: 'all', label: m.filter_all }
	] as const;
	const days = { today: m.group_today, yesterday: m.group_yesterday, earlier: m.group_earlier };

	let filter = $state<Filter>('unread');
	let feedId = $state<number>();
	let feeds = $state<Feed[]>();
	let list = $state<ItemPage>();
	let failed = $state(false);
	let now = $state(Date.now());
	let notice = $state('');
	let rowErrors = $state<Record<number, string>>({});
	let loadingMore = $state(false);
	let moreFailed = $state(false);
	let confirming = $state(false);
	let markingAll = $state(false);
	let markFailed = $state<string>();
	let heading = $state<HTMLHeadingElement>();
	let markButton = $state<HTMLButtonElement | null>(null);
	let moreButton = $state<HTMLButtonElement | null>(null);
	// Changes with every new list, so that a late answer for an older one is dropped.
	let generation = 0;
	const changing: number[] = [];
	let focusNext = false;

	const firstStart = $derived(feeds?.length === 0);
	const selected = $derived(feeds?.find((feed) => feed.id === feedId));
	const groups = $derived(list ? byDay(list.items, now) : []);
	const waiting = $derived(
		(feedId === undefined ? (feeds ?? []) : selected ? [selected] : []).some(
			(feed) => feed.status === 'pending'
		)
	);
	const polling = $derived(waiting && list?.items.length === 0);
	const title = $derived(
		!list || firstStart
			? m.nav_items()
			: filter === 'unread'
				? m.items_unread_title({ count: list.unread ?? 0 })
				: m.filter_all()
	);

	/** An expired session goes to the login screen, as on any change of page. */
	function signedOut(error: string) {
		if (error !== 'unauthorized') return false;
		void goto(resolve('/login'));
		return true;
	}

	/** Reads the feeds and the first page. quiet: the list stays on screen meanwhile. */
	async function load(quiet = false) {
		const seen = ++generation;
		if (!quiet) {
			list = undefined;
			failed = false;
			rowErrors = {};
			markFailed = undefined;
		}
		loadingMore = false;
		moreFailed = false;
		const [subscribed, items] = await Promise.all([
			listFeeds(fetch),
			listItems(fetch, filter, feedId)
		]);
		if (seen !== generation) return;
		now = Date.now();
		if (subscribed.ok) feeds = subscribed.data.feeds;
		// The chosen feed was unsubscribed elsewhere.
		if (!items.ok && items.error === 'not_found' && feedId !== undefined) {
			feedId = undefined;
			return load(quiet);
		}
		if (!subscribed.ok || !items.ok) {
			const error = !subscribed.ok ? subscribed.error : !items.ok ? items.error : '';
			if (!signedOut(error) && !list) failed = true;
			return;
		}
		list = items.data;
	}

	onMount(() => {
		void load();
		const clock = setInterval(() => (now = Date.now()), 60_000);
		return () => clearInterval(clock);
	});

	$effect(() => {
		if (!polling) return;
		let timer: ReturnType<typeof setTimeout>;
		let stopped = false;
		const next = () => {
			timer = setTimeout(async () => {
				if (document.visibilityState === 'visible') await load(true);
				if (!stopped) next();
			}, POLL_MS);
		};
		next();
		return () => {
			stopped = true;
			clearTimeout(timer);
		};
	});

	// Scrolling to the end reads the next page. After a failure only the button does.
	$effect(() => {
		if (!moreButton || !list?.next_cursor || moreFailed) return;
		const observer = new IntersectionObserver((entries) => {
			if (entries.some((entry) => entry.isIntersecting)) void more();
		});
		observer.observe(moreButton);
		return () => observer.disconnect();
	});

	async function more(pressed = false) {
		// A press moves the focus to what arrives, also if scrolling already asked for it.
		if (pressed) focusNext = true;
		const cursor = list?.next_cursor;
		if (!cursor || loadingMore) return;
		const seen = generation;
		loadingMore = true;
		moreFailed = false;
		const result = await listItems(fetch, filter, feedId, cursor);
		if (seen !== generation || !list) return;
		loadingMore = false;
		if (!result.ok) {
			focusNext = false;
			if (result.error === 'not_found') void load();
			else if (!signedOut(result.error)) moreFailed = true;
			return;
		}
		const shown = new Set(list.items.map((item) => item.id));
		const added = result.data.items.filter((item) => !shown.has(item.id));
		const onButton = document.activeElement === moreButton;
		list.items.push(...added);
		list.next_cursor = result.data.next_cursor;
		now = Date.now();
		const move = focusNext || (onButton && !list.next_cursor);
		focusNext = false;
		if (move && added.length) {
			await tick();
			document.getElementById(`item-${added[0].id}`)?.focus();
		}
	}

	async function change(item: Item, read: boolean) {
		if (!list || item.read === read || changing.includes(item.id)) return;
		const seen = generation;
		const count = (by: number) => {
			if (seen === generation && list?.unread != null) list.unread = Math.max(0, list.unread + by);
		};
		changing.push(item.id);
		delete rowErrors[item.id];
		notice = '';
		item.read = read;
		count(read ? -1 : 1);
		const result = await setRead(fetch, item.id, read);
		changing.splice(changing.indexOf(item.id), 1);
		if (result.ok) return;
		if (signedOut(result.error)) return;
		// not_found: it left the list, for example by unsubscribing elsewhere.
		if (result.error === 'not_found') {
			void load();
			return;
		}
		item.read = !read;
		count(read ? 1 : -1);
		rowErrors[item.id] = result.error;
	}

	function choose(value: string) {
		if (value === filter) return;
		filter = value as Filter;
		notice = '';
		void load();
	}

	function chooseFeed(event: Event & { currentTarget: HTMLSelectElement }) {
		const value = event.currentTarget.value;
		feedId = value ? Number(value) : undefined;
		notice = '';
		void load();
	}

	/** The button that had the focus may be gone once nothing is unread. */
	async function keepFocus() {
		await tick();
		const active = document.activeElement;
		if (!active || active === document.body) heading?.focus();
	}

	async function readAll() {
		confirming = false;
		if (!list || markingAll) return;
		markingAll = true;
		markFailed = undefined;
		notice = '';
		const seen = generation;
		const result = await markAllRead(fetch, filter, feedId, list.time);
		markingAll = false;
		if (!result.ok && result.error !== 'not_found') {
			if (!signedOut(result.error) && seen === generation) markFailed = result.error;
			return;
		}
		if (result.ok) notice = m.marked_all();
		await load();
		await keepFocus();
	}
</script>

<svelte:head>
	<title>{m.nav_items()} · special-palm-tree</title>
</svelte:head>

<div class="flex items-center justify-between gap-2">
	<h1 bind:this={heading} tabindex="-1">{title}</h1>
	{#if list && !firstStart && (list.unread ?? 0) > 0}
		<Button
			bind:ref={markButton}
			variant="ghost"
			size="icon-lg"
			class="-mr-3 min-h-11 min-w-11"
			aria-label={m.mark_all_read()}
			title={m.mark_all_read()}
			onclick={() => (confirming = true)}
		>
			<DoubleCheck class="size-5" aria-hidden="true" />
		</Button>
	{/if}
</div>

{#snippet content()}
	{#if failed}
		<p class="mt-4" role="alert">{m.error_failed()}</p>
		<Button class="mt-4 min-h-11" onclick={() => load()}>{m.retry()}</Button>
	{:else if !list}
		<div class="mt-4 flex flex-col gap-4" aria-busy="true">
			<span class="sr-only">{m.loading()}</span>
			{#each [1, 2, 3, 4, 5, 6] as row (row)}
				<div class="flex flex-col gap-2">
					<Skeleton class="h-4 w-4/5" />
					<Skeleton class="h-3 w-2/5" />
				</div>
			{/each}
		</div>
	{:else if list.items.length === 0}
		{#if waiting}
			<p class="mt-4" role="status">{m.feed_pending()}</p>
			<Button href={resolve('/feeds')} variant="outline" class="mt-3 min-h-11">
				{m.items_check_feeds()}
			</Button>
		{:else if filter === 'unread'}
			<p class="mt-4">{m.items_all_read()}</p>
			<Button variant="outline" class="mt-3 min-h-11" onclick={() => choose('all')}>
				{m.items_show_all()}
			</Button>
		{:else}
			<p class="mt-4">{m.items_none()}</p>
			<Button href={resolve('/feeds')} variant="outline" class="mt-3 min-h-11">
				{m.items_check_feeds()}
			</Button>
		{/if}
	{:else}
		{#each groups as group (group.day)}
			<h2 class="text-muted-foreground mt-3 text-[0.8125rem]">{days[group.day]()}</h2>
			<ul class="flex flex-col gap-1">
				{#each group.items as item (item.id)}
					<ItemRow
						{item}
						{now}
						error={rowErrors[item.id]}
						onopen={() => change(item, true)}
						ontoggle={() => change(item, !item.read)}
					/>
				{/each}
			</ul>
		{/each}
		<div aria-live="polite">
			{#if loadingMore}
				<p class="text-muted-foreground mt-3 text-sm">{m.loading()}</p>
			{:else if moreFailed}
				<p class="text-destructive mt-3 text-sm">{m.error_failed()}</p>
			{/if}
		</div>
		{#if list.next_cursor}
			<Button
				bind:ref={moreButton}
				variant="outline"
				class="mt-3 min-h-11 w-full"
				onclick={() => more(true)}
			>
				{moreFailed ? m.retry() : m.load_more()}
			</Button>
		{/if}
	{/if}
{/snippet}

{#if firstStart}
	<!-- user-flow.md section 3. -->
	<p class="mt-4">{m.start_body()}</p>
	<ol class="mt-4 flex flex-col items-start gap-3">
		<li>
			<Button href={resolve('/settings')} class="min-h-11">{m.start_discord()}</Button>
			<p class="text-muted-foreground mt-1 text-sm">{m.start_discord_why()}</p>
		</li>
		<li>
			<Button href={resolve('/feeds')} variant="outline" class="min-h-11">
				{m.start_feed()}
			</Button>
		</li>
	</ol>
{:else}
	<Tabs.Root value={filter} onValueChange={choose}>
		<div class="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
			<Tabs.List aria-label={m.filter_label()} class="-ml-2 flex flex-wrap">
				{#each filters as { value, label } (value)}
					<Tabs.Trigger
						{value}
						class="text-muted-foreground data-[state=active]:text-foreground min-h-11 min-w-11 px-2 data-[state=active]:font-bold"
					>
						{label()}
					</Tabs.Trigger>
				{/each}
			</Tabs.List>
			{#if feeds}
				<div class="wide:w-auto flex w-full max-w-full items-center gap-2">
					<label for="feed-select" class="shrink-0">{m.feed_select_label()}</label>
					<select
						id="feed-select"
						class="border-input bg-background wide:max-w-64 min-h-11 w-full min-w-0 rounded-lg border px-2"
						onchange={chooseFeed}
					>
						<option value="" selected={feedId === undefined}>{m.feed_select_all()}</option>
						{#each feeds as feed (feed.id)}
							<option value={feed.id} selected={feed.id === feedId}>
								{feed.title || feed.url}
							</option>
						{/each}
					</select>
				</div>
			{/if}
		</div>

		<p class="text-muted-foreground text-sm" role="status">{notice}</p>
		{#if markFailed !== undefined}
			<p class="text-destructive text-sm" role="alert">{problemText(markFailed)}</p>
			<Button variant="outline" class="mt-1 min-h-11" onclick={readAll}>{m.retry()}</Button>
		{/if}

		{#each filters as { value } (value)}
			<Tabs.Content {value}>
				{#if filter === value}{@render content()}{/if}
			</Tabs.Content>
		{/each}
	</Tabs.Root>
{/if}

<ConfirmDialog
	open={confirming}
	title={selected
		? m.mark_all_feed_title({ name: selected.title || selected.url })
		: m.mark_all_title()}
	description={m.mark_all_body()}
	action={m.mark_all_read()}
	variant="default"
	onconfirm={readAll}
	oncancel={() => (confirming = false)}
	onclosed={() => (markButton?.isConnected ? markButton : heading)?.focus()}
/>
