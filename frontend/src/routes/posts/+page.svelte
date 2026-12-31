<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import { Tabs } from 'bits-ui';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { track } from '#lib/analytics.svelte.js';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import ItemRow from '#lib/components/ItemRow.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { type Feed, listFeeds, problemText } from '#lib/feeds.js';
	import {
		byDay,
		deleteSaved,
		type Filter,
		type Item,
		type ItemPage,
		listItems,
		markAllRead,
		savePost,
		saveProblem,
		saveUrl,
		setRead,
		unsavePost
	} from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { keep } from '#lib/reader/keep.js';
	import { keptArticles, soon, watch } from '#lib/reader/store.js';
	import DoubleCheck from '~icons/iconoir/double-check';
	import Plus from '~icons/iconoir/plus';

	/** How often an empty list is read again while a feed is still being processed. */
	const POLL_MS = 10_000;

	const filters = [
		{ value: 'unread', label: m.filter_unread },
		{ value: 'all', label: m.filter_all },
		{ value: 'saved', label: m.filter_saved }
	] as const;
	const days = { today: m.group_today, yesterday: m.group_yesterday, earlier: m.group_earlier };

	// From the layout: the account the server named.
	let { data }: { data?: { account?: string } } = $props();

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
	// undefined: the user has not chosen, so the field is open at the first start.
	let chosen = $state<boolean>();
	let address = $state('');
	let saving = $state(false);
	let saveError = $state<string>();
	let addButton = $state<HTMLButtonElement | null>(null);
	let addInput = $state<HTMLInputElement | null>(null);
	const bookmarking: number[] = [];
	let deleting = $state<Item>();
	let confirmingDelete = $state(false);
	let afterDialog: HTMLElement | null = null;

	// The Reader of this device: the id of each kept article by its address.
	const kept = new SvelteMap<string, string>();
	let keeping = $state<number>();
	let keepErrors = $state<Record<number, string>>({});
	let unsaved = $state<Record<number, string>>({});
	let justKept = $state<number>();

	async function readKept() {
		const account = data?.account;
		const found = account ? await soon(() => keptArticles(account), 2000) : undefined;
		if (account !== data?.account) return;
		kept.clear();
		for (const [url, id] of found ?? []) kept.set(url, id);
	}

	$effect(() => {
		void readKept();
	});
	onMount(() =>
		watch((change) => {
			if (change.account !== undefined && change.account !== data?.account) kept.clear();
			else void readKept();
		})
	);

	async function keepPost(item: Item) {
		const account = data?.account;
		if (!account) return;
		const id = kept.get(item.url);
		if (id !== undefined) {
			// eslint-disable-next-line svelte/no-navigation-without-resolve -- built with resolve()
			void goto(`${resolve('/reader')}?item=${encodeURIComponent(id)}`);
			return;
		}
		delete unsaved[item.id];
		// The server takes one at a time.
		if (keeping !== undefined) {
			keepErrors[item.id] = 'reader_busy';
			return;
		}
		delete keepErrors[item.id];
		justKept = undefined;
		keeping = item.id;
		const source = item.feed_id === null ? '' : item.source;
		const result = await keep(fetch, account, {
			id: item.id,
			url: item.url,
			title: item.title,
			source
		});
		keeping = undefined;
		if (!result.ok) {
			if (signedOut(result.error)) return;
			// The post is gone from the list.
			if (result.error === 'not_found') void load(true);
			else keepErrors[item.id] = result.error;
			return;
		}
		kept.set(item.url, result.id);
		justKept = item.id;
		track('reader_save');
		// Kept posts are also saved on the server, so that other devices can keep them again.
		// The row of the list may have been replaced meanwhile.
		const row = list?.items.find(({ id }) => id === item.id) ?? item;
		if (row.saved_id === null) await bookmark(row, true);
	}

	// No feed and nothing saved.
	const firstStart = $derived(feeds?.length === 0 && list?.has_saved === false);
	const open = $derived(chosen ?? firstStart);
	const selected = $derived(feeds?.find((feed) => feed.id === feedId));
	const groups = $derived(list ? byDay(list.items, now) : []);
	const waiting = $derived(
		(feedId === undefined ? (feeds ?? []) : selected ? [selected] : []).some(
			(feed) => feed.status === 'pending'
		)
	);
	const polling = $derived(waiting && filter !== 'saved' && list?.items.length === 0);
	const title = $derived(
		!list || firstStart
			? m.nav_items()
			: filter === 'unread'
				? m.items_unread_title({ count: list.unread ?? 0 })
				: filter === 'all'
					? m.filter_all()
					: m.filter_saved()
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

	function opened(item: Item) {
		track('item_open', {
			item_type: item.feed_id === null && item.direct ? 'saved_url' : 'feed'
		});
		void change(item, true);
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

	/** For a button that is gone once pressed: the focus goes to the heading. */
	function fromGone(run: () => unknown) {
		heading?.focus();
		void run();
	}

	async function toggleField() {
		// Closing would hide how a pending save ends.
		if (saving && open) return;
		chosen = !open;
		saveError = undefined;
		await tick();
		if (chosen) addInput?.focus();
		else addButton?.focus();
	}

	function onkeydown(event: KeyboardEvent) {
		if (event.key === 'Escape' && !event.isComposing) void toggleField();
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (saving) return;
		notice = '';
		const url = address.trim();
		if (!url) {
			saveError = 'blocked_url';
			addInput?.focus();
			return;
		}
		saving = true;
		chosen = true;
		saveError = undefined;
		const result = await saveUrl(fetch, url);
		saving = false;
		if (!result.ok) {
			if (signedOut(result.error)) return;
			saveError = result.error;
			// The answer of an earlier try may have been lost.
			if (result.error === 'already_saved') void load(true);
			await tick();
			addInput?.focus();
			return;
		}
		track('url_save');
		address = '';
		chosen = false;
		notice = m.url_saved();
		// A saved URL belongs to no feed, so it shows under all of them.
		feedId = undefined;
		await load(true);
		await tick();
		addButton?.focus();
	}

	/** A saved item is gone: take its row away and unmark the posts of its address. */
	async function forget(savedId: number) {
		if (!list) return;
		const index = list.items.findIndex((item) => item.feed_id === null && item.id === savedId);
		const gone = list.items[index];
		if (gone) {
			list.items.splice(index, 1);
			if (!gone.read && list.unread != null) list.unread = Math.max(0, list.unread - 1);
		}
		for (const item of list.items) {
			if (item.saved_id !== savedId) continue;
			item.saved_id = null;
			item.direct = false;
		}
		// What is left to show, or whether this is a first start, is the server's to say.
		if (!list.items.length || !feeds?.length) await load(true);
		if (!gone) return;
		await tick();
		const active = document.activeElement;
		if (active && active !== document.body) return;
		const next = list?.items[Math.min(index, list.items.length - 1)];
		(next ? document.getElementById(`item-${next.id}`) : heading)?.focus();
	}

	/** keptNow: saved because it was kept, so a failure is told as such. */
	async function bookmark(item: Item, keptNow = false) {
		// What was kept is saved also while the list is being read again.
		if ((!list && !keptNow) || bookmarking.includes(item.id)) return;
		bookmarking.push(item.id);
		delete rowErrors[item.id];
		notice = '';
		const savedId = item.saved_id;
		if (savedId === null) {
			const result = await savePost(fetch, item.id);
			if (result.ok) {
				track('item_save');
				item.saved_id = result.data.saved_id;
				item.direct = result.data.direct;
				if (list) list.has_saved = true;
				delete unsaved[item.id];
			} else if (keptNow && !signedOut(result.error)) unsaved[item.id] = result.error;
			else failure(item, result.error);
		} else {
			// A row of the saved item itself, or a post that was saved from the feed.
			const result = await (item.feed_id === null ? deleteSaved : unsavePost)(fetch, item.id);
			if (result.ok || (item.feed_id === null && result.error === 'not_found')) {
				if (result.ok) track('item_unsave');
				await forget(savedId);
			} else failure(item, result.error);
		}
		bookmarking.splice(bookmarking.indexOf(item.id), 1);
	}

	function failure(item: Item, error: string) {
		if (signedOut(error)) return;
		// The list is behind: what it shows as saved or present has changed.
		if (error === 'not_found' || error === 'saved_directly') void load(true);
		else rowErrors[item.id] = error;
	}

	function askDelete(item: Item, opener: HTMLElement) {
		deleting = item;
		afterDialog = opener;
		confirmingDelete = true;
	}

	async function remove(item: Item) {
		confirmingDelete = false;
		const savedId = item.saved_id;
		if (savedId === null || bookmarking.includes(item.id)) return;
		bookmarking.push(item.id);
		delete rowErrors[item.id];
		notice = '';
		const result = await deleteSaved(fetch, savedId);
		bookmarking.splice(bookmarking.indexOf(item.id), 1);
		// not_found: it is already gone.
		if (!result.ok && result.error !== 'not_found') {
			failure(item, result.error);
			return;
		}
		if (result.ok) track('item_unsave');
		notice = m.item_deleted();
		await forget(savedId);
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

<div class="flex flex-wrap items-center justify-between gap-2">
	<h1 bind:this={heading} tabindex="-1">{title}</h1>
	{#if list}
		<div class="-mr-3 ml-auto flex">
			<Button
				bind:ref={addButton}
				variant="ghost"
				size="icon-lg"
				class="min-h-11 min-w-11"
				aria-label={m.url_save()}
				title={m.url_save()}
				aria-expanded={open}
				aria-controls={open ? 'save-url' : undefined}
				onclick={toggleField}
			>
				<Plus class="size-5" aria-hidden="true" />
			</Button>
			{#if !firstStart && (list.unread ?? 0) > 0}
				<Button
					bind:ref={markButton}
					variant="ghost"
					size="icon-lg"
					class="min-h-11 min-w-11"
					aria-label={m.mark_all_read()}
					title={m.mark_all_read()}
					onclick={() => (confirming = true)}
				>
					<DoubleCheck class="size-5" aria-hidden="true" />
				</Button>
			{/if}
		</div>
	{/if}
</div>

{#if list && open}
	<form id="save-url" class="mt-3 flex flex-col gap-1" novalidate onsubmit={save}>
		<label for="save-address">{m.url_label()}</label>
		<div class="flex flex-wrap gap-2">
			<div class="min-w-[min(100%,14rem)] flex-1">
				<Input
					bind:ref={addInput}
					bind:value={address}
					id="save-address"
					type="url"
					autocomplete="off"
					autocapitalize="off"
					spellcheck="false"
					enterkeyhint="send"
					required
					readonly={saving}
					aria-invalid={saveError !== undefined}
					aria-describedby={saveError === undefined ? undefined : 'save-address-error'}
					oninput={() => (saveError = undefined)}
					{onkeydown}
				/>
			</div>
			<Button
				type="submit"
				class="min-h-11 flex-auto px-4 text-base sm:flex-none"
				disabled={saving}
			>
				{saveError === '' ? m.retry() : m.url_submit()}
			</Button>
		</div>
		<div aria-live="polite">
			{#if saving}
				<p class="text-muted-foreground text-sm">{m.url_saving()}</p>
			{:else if saveError !== undefined}
				<p id="save-address-error" class="text-destructive text-sm">{saveProblem(saveError)}</p>
			{/if}
		</div>
	</form>
{/if}

<p class="text-muted-foreground text-sm" role="status">{notice}</p>

{#snippet content()}
	{#if failed}
		<p class="mt-4" role="alert">{m.error_failed()}</p>
		<Button class="mt-4 min-h-11" onclick={() => fromGone(load)}>{m.retry()}</Button>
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
		{#if filter === 'saved'}
			<p class="mt-4">{m.items_none_saved()}</p>
			<Button variant="outline" class="mt-3 min-h-11" onclick={() => fromGone(() => choose('all'))}>
				{m.items_show_all()}
			</Button>
		{:else if waiting}
			<p class="mt-4" role="status">{m.feed_pending()}</p>
			<Button href={resolve('/feeds')} variant="outline" class="mt-3 min-h-11">
				{m.items_check_feeds()}
			</Button>
		{:else if filter === 'unread'}
			<p class="mt-4">{m.items_all_read()}</p>
			<Button variant="outline" class="mt-3 min-h-11" onclick={() => fromGone(() => choose('all'))}>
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
						onopen={() => opened(item)}
						ontoggle={() => change(item, !item.read)}
						onsave={() => bookmark(item)}
						ondelete={(opener) => askDelete(item, opener)}
						reader={data?.account
							? {
									kept: kept.has(item.url),
									keeping: keeping === item.id,
									error: keepErrors[item.id],
									unsaved: unsaved[item.id],
									done: justKept === item.id
								}
							: undefined}
						onkeep={() => keepPost(item)}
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
			{#if feeds && filter !== 'saved'}
				<div
					class="wide:w-auto flex w-full max-w-full flex-wrap items-center gap-x-2 wide:flex-nowrap"
				>
					<label for="feed-select" class="shrink-0">{m.feed_select_label()}</label>
					<select
						id="feed-select"
						class="border-input bg-background wide:max-w-64 min-h-11 min-w-0 flex-1 basis-40 rounded-lg border px-2"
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

		{#if markFailed !== undefined}
			<p class="text-destructive text-sm" role="alert">{problemText(markFailed)}</p>
			<Button variant="outline" class="mt-1 min-h-11" onclick={() => fromGone(readAll)}>
				{m.retry()}
			</Button>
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
	title={selected && filter !== 'saved'
		? m.mark_all_feed_title({ name: selected.title || selected.url })
		: m.mark_all_title()}
	description={m.mark_all_body()}
	action={m.mark_all_read()}
	variant="default"
	onconfirm={readAll}
	oncancel={() => (confirming = false)}
	onclosed={() => (markButton?.isConnected ? markButton : heading)?.focus()}
/>

<ConfirmDialog
	open={confirmingDelete}
	title={m.item_delete_title()}
	description={m.item_delete_body()}
	action={m.item_delete_action()}
	onconfirm={() => deleting && void remove(deleting)}
	oncancel={() => (confirmingDelete = false)}
	onclosed={() => (afterDialog?.isConnected ? afterDialog : heading)?.focus()}
/>
