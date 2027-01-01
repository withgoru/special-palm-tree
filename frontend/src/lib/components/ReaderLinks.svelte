<!--
	The addresses tab of the Reader: the saved links, the same list as that of the links screen, with
	the field that adds to it. A link is kept on this device only when its button is pressed.
-->
<script lang="ts">
	import { onMount, tick, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { followAccount } from '#lib/accountChange.js';
	import { type Adding, adding, type Saved } from '#lib/adding.svelte.js';
	import { track } from '#lib/analytics.svelte.js';
	import AddingRows from '#lib/components/AddingRows.svelte';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import UrlForm from '#lib/components/UrlForm.svelte';
	import { timeText } from '#lib/feeds.js';
	import { takeFocus } from '#lib/focus.js';
	import {
		alreadySaved,
		catchUp,
		deleteSaved,
		domainOf,
		fillPending,
		isNaver,
		type Item,
		type ItemPage,
		listItems,
		markOpened,
		saveProblem,
		webUrl
	} from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { pollPending } from '#lib/pending.js';
	import { keepProblem } from '#lib/reader/keep.js';
	import { Keeper } from '#lib/reader/keeper.svelte.js';
	import Trash from '~icons/iconoir/trash';

	let {
		account,
		offline,
		onretry
	}: {
		/** Of this device's articles. Undefined: none is known, nothing can be kept. */
		account?: string;
		offline: boolean;
		/** Asks the server again. Only when the device has a network but the server gave no answer. */
		onretry?: () => Promise<unknown>;
	} = $props();

	let address = $state('');
	let problem = $state<string>();
	let notice = $state('');
	// The notice is also on a row, so it is for a screen reader only.
	let unseen = $state(false);
	let list = $state<ItemPage>();
	let failed = $state(false);
	let loadingMore = $state(false);
	let moreFailed = $state(false);
	let now = $state(Date.now());
	let input = $state<HTMLInputElement | null>(null);
	let retrying = $state(false);
	let retryFailed = $state(false);
	let rowErrors = $state<Record<number, boolean>>({});
	let deleting = $state<Item>();
	let confirmingDelete = $state(false);
	let afterDialog: HTMLElement | null = null;
	const removing: number[] = [];
	// Readings of the first page that have not answered.
	let reading = 0;
	// Changes with every new list, so that a late answer for an older one is dropped.
	let generation = 0;
	// Changes only when the screen is cleared for another account: what is done for one account
	// applies to whatever list is on screen by the time it is answered.
	let epoch = 0;

	const keeper = new Keeper(() => account, 'addresses');

	async function retry(button: HTMLElement) {
		if (retrying) return;
		retrying = true;
		retryFailed = false;
		await onretry?.();
		await tick();
		retrying = false;
		retryFailed = offline;
		if (!offline) takeFocus(input, button);
	}

	/** An expired session goes to the login screen. */
	function signedOut(error: string) {
		if (error !== 'unauthorized') return false;
		void goto(resolve('/login'));
		return true;
	}

	/** Reads the first page. What is listed stays meanwhile. */
	async function load() {
		const seen = ++generation;
		failed = loadingMore = moreFailed = false;
		reading++;
		const result = await listItems(fetch, 'links');
		reading--;
		if (seen !== generation) return;
		now = Date.now();
		if (result.ok) list = result.data;
		else if (!signedOut(result.error) && !list) failed = true;
	}

	/** Takes the links off the screen, and drops the answers on their way. */
	function drop() {
		generation++;
		list = undefined;
		failed = loadingMore = moreFailed = false;
		rowErrors = {};
		confirmingDelete = false;
		deleting = undefined;
	}

	/** Signed out or another account, in another tab: nothing of the one before stays. */
	function clear() {
		epoch++;
		drop();
		address = notice = '';
		problem = undefined;
	}

	// Of one account. Without the server there is none to show.
	const current = $derived(account);
	const away = $derived(offline);
	let owner: string | undefined;
	$effect(() => {
		const next = current;
		const unreachable = away;
		untrack(() => {
			if (owner !== undefined && next !== owner) clear();
			else if (unreachable) drop();
			owner = next;
			if (!unreachable) void load();
		});
	});

	const waiting = $derived(
		list?.items
			.filter((item) => item.pending)
			.map((item) => item.id)
			.join()
	);
	$effect(() => {
		if (waiting) return pollPending(refresh);
	});

	/** Fills in what was read meanwhile. */
	async function refresh() {
		const seen = generation;
		const result = await listItems(fetch, 'links');
		if (seen !== generation || !list) return;
		if (result.ok) fillPending(list.items, result.data.items);
		else signedOut(result.error);
	}

	/** Brings a stored link, and whatever else arrived meanwhile, into the list. */
	async function show() {
		// A first reading on its way may have been asked for before the link was stored.
		if (!list || reading) return load();
		const seen = generation;
		const result = await listItems(fetch, 'links');
		if (seen !== generation || !list) return;
		if (!result.ok) return void signedOut(result.error);
		now = Date.now();
		list = catchUp(list, result.data);
	}

	async function more() {
		const cursor = list?.next_cursor;
		if (!cursor || loadingMore) return;
		const seen = generation;
		const button = document.activeElement;
		loadingMore = true;
		moreFailed = false;
		const result = await listItems(fetch, 'links', undefined, cursor);
		if (seen !== generation || !list) return;
		loadingMore = false;
		if (!result.ok) {
			if (!signedOut(result.error)) moreFailed = true;
			return;
		}
		const ids = new Set(list.items.map((item) => item.id));
		const added = result.data.items.filter((item) => !ids.has(item.id));
		const onButton = document.activeElement === button;
		list.items.push(...added);
		list.next_cursor = result.data.next_cursor;
		now = Date.now();
		if (onButton && added.length) {
			await tick();
			document.getElementById(`added-${added[0].id}`)?.focus();
		}
	}

	function say(text: string, hidden = false) {
		notice = text;
		unseen = hidden;
	}

	function save(event: SubmitEvent) {
		event.preventDefault();
		if (offline) return;
		const url = address.trim();
		if (!url) problem = 'blocked_url';
		else {
			address = '';
			problem = undefined;
			say(m.adding_started({ site: domainOf(url) }), true);
			adding.add(url, false);
		}
		// Ready for the next address.
		input?.focus();
	}

	/** Moves the focus to a link, if the row that is about to go has it. */
	function follower(row: Adding) {
		const focused = document.getElementById(`adding-${row.key}`)?.contains(document.activeElement);
		return async (id: number) => {
			if (!focused) return;
			await tick();
			document.getElementById(`added-${id}`)?.focus();
		};
	}

	async function answered(result: Saved, row: Adding) {
		const follow = follower(row);
		if (result.ok) {
			say(m.url_saved());
			await show();
			return follow(result.data.id);
		}
		if (signedOut(result.error)) return;
		const found = alreadySaved(result);
		if (found) await show();
		// Listed already: the row of the failed addition has nothing to add.
		if (found && list?.items.some((item) => item.id === found.id)) {
			say(saveProblem(result.error));
			await follow(found.id);
			adding.remove(row.key);
			return;
		}
		const reason = saveProblem(result.error);
		say(m.adding_failed({ site: domainOf(row.url), reason }), true);
	}

	onMount(() => {
		const clock = setInterval(() => (now = Date.now()), 60_000);
		const leave = adding.listen(answered);
		const unfollow = followAccount(
			() => account,
			clear,
			() => !offline && load()
		);
		return () => {
			clearInterval(clock);
			leave();
			unfollow();
		};
	});

	function resend(row: Adding) {
		if (offline) return;
		say(m.adding_started({ site: domainOf(row.url) }), true);
		adding.retry(row.key);
		// Its buttons are gone.
		document.getElementById(`adding-${row.key}`)?.focus();
	}

	function edit(row: Adding) {
		address = row.url;
		problem = undefined;
		adding.remove(row.key);
		input?.focus();
	}

	function dismiss(row: Adding) {
		adding.remove(row.key);
		input?.focus();
	}

	async function keepLink(item: Item) {
		const result = await keeper.press(item);
		if (result === 'unauthorized') signedOut(result);
		// The link is gone from the server.
		else if (result === 'not_found') void load();
	}

	async function opened(item: Item) {
		track('item_open', { item_type: 'saved_url' });
		const result = await markOpened(fetch, item);
		if (result && !result.ok) signedOut(result.error);
	}

	function askDelete(item: Item, opener: HTMLElement) {
		deleting = item;
		afterDialog = opener;
		confirmingDelete = true;
	}

	async function remove(item: Item) {
		confirmingDelete = false;
		if (removing.includes(item.id)) return;
		removing.push(item.id);
		delete rowErrors[item.id];
		say('');
		const seen = epoch;
		const result = await deleteSaved(fetch, item.id);
		removing.splice(removing.indexOf(item.id), 1);
		if (seen !== epoch) return;
		// not_found: it is already gone.
		if (!result.ok && result.error !== 'not_found') {
			if (!signedOut(result.error)) rowErrors[item.id] = true;
			return;
		}
		if (result.ok) track('item_unsave');
		say(m.item_deleted());
		const index = list?.items.findIndex((each) => each.id === item.id) ?? -1;
		if (!list || index < 0) return;
		list.items.splice(index, 1);
		// More may be left than was read.
		if (!list.items.length && list.next_cursor) await load();
		await tick();
		const active = document.activeElement;
		if (active && active !== document.body) return;
		const next = list?.items[Math.min(index, list.items.length - 1)];
		(next ? document.getElementById(`added-${next.id}`) : input)?.focus();
	}
</script>

<UrlForm
	id="reader-address"
	label={m.url_label()}
	submit={m.url_submit()}
	bind:value={address}
	bind:input
	bind:problem
	disabled={offline}
	describedby={offline ? 'reader-add-offline' : undefined}
	onsubmit={save}
>
	{#snippet status()}
		<p id="reader-add-offline" class="text-muted-foreground text-sm">{m.reader_add_offline()}</p>
		{#if retryFailed}
			<p class="text-destructive text-sm">{m.error_failed()}</p>
		{/if}
	{/snippet}
	{#if offline && onretry}
		<!-- aria-disabled: it keeps the focus while the server is asked. -->
		<Button
			variant="outline"
			class="min-h-11 self-start aria-disabled:opacity-50"
			aria-disabled={retrying}
			onclick={(event: MouseEvent) => retry(event.currentTarget as HTMLElement)}
		>
			{m.retry()}
		</Button>
	{/if}
</UrlForm>
<p class={['text-muted-foreground text-sm', unseen && 'sr-only']} role="status">{notice}</p>

<AddingRows rows={adding.rows} onretry={resend} onedit={edit} ondismiss={dismiss} />

{#if offline}
	<!-- The field above says why there is no list. -->
{:else if failed}
	<p class="text-destructive text-sm" role="alert">{m.reader_links_failed()}</p>
	<Button variant="outline" class="mt-1 min-h-11" onclick={() => load()}>{m.retry()}</Button>
{:else if !list}
	<p class="text-muted-foreground text-sm">{m.loading()}</p>
{:else}
	{#if !list.items.length && !list.next_cursor && !adding.rows.length}
		<p class="mt-4">{m.reader_no_links()}</p>
	{/if}
	<ul class="flex flex-col gap-1" aria-label={m.reader_add_list()}>
		{#each list.items as item (item.id)}
			{const title = $derived(item.title || item.url)}
			{const state = $derived(keeper.state(item))}
			<li id="added-{item.id}" tabindex="-1" class="min-w-0 py-1">
				<bdi class="font-heading block text-[0.9375rem] font-semibold [overflow-wrap:anywhere]">
					{title}
				</bdi>
				<p class="text-muted-foreground text-sm [overflow-wrap:anywhere]">
					<bdi>{domainOf(item.url)}</bdi> · {timeText(item.time, now, getLocale())}
				</p>
				{#if title !== item.url}
					<p class="text-muted-foreground truncate text-sm" title={item.url}>
						<bdi>{item.url}</bdi>
					</p>
				{/if}
				{#if item.pending}
					<p id="added-pending-{item.id}" class="text-muted-foreground text-sm">
						{m.link_pending()}
					</p>
				{/if}
				<div class="flex flex-wrap items-center gap-x-3">
					<!-- A Naver link is not fetched, so it cannot be kept. -->
					{#if state && !isNaver(item.url)}
						<!-- One button in every state, so that it keeps the focus. -->
						<Button
							variant="ghost"
							class="text-primary min-h-11 min-w-11 px-1 hover:bg-transparent hover:underline aria-disabled:opacity-50 dark:hover:bg-transparent"
							aria-label={state.keeping
								? m.reader_keeping_of({ title })
								: state.kept
									? m.reader_read_of({ title })
									: m.reader_keep_of({ title })}
							aria-disabled={state.keeping || (item.pending && !state.kept)}
							aria-describedby={item.pending ? `added-pending-${item.id}` : undefined}
							onclick={() => !state.keeping && (!item.pending || state.kept) && keepLink(item)}
						>
							{state.keeping ? m.reader_keeping() : state.kept ? m.reader_read() : m.reader_keep()}
						</Button>
					{/if}
					{#if webUrl(item.url)}
						<!-- The page's own address, not a route of this app. -->
						<!-- eslint-disable svelte/no-navigation-without-resolve -->
						<a
							href={webUrl(item.url)}
							target="_blank"
							rel="noopener noreferrer"
							class="text-primary flex min-h-11 items-center text-sm font-medium hover:underline"
							aria-label={m.link_open_of({ title })}
							onclick={() => opened(item)}
							onauxclick={(event) => event.button === 1 && opened(item)}
						>
							{m.link_open()}
						</a>
						<!-- eslint-enable svelte/no-navigation-without-resolve -->
					{/if}
					<Button
						variant="ghost"
						size="icon-lg"
						class="text-muted-foreground -mr-3 ml-auto min-h-11 min-w-11"
						aria-label={m.item_delete({ title })}
						title={m.item_delete({ title })}
						onclick={(event: MouseEvent) => askDelete(item, event.currentTarget as HTMLElement)}
					>
						<Trash class="size-5" aria-hidden="true" />
					</Button>
				</div>
				<div aria-live="polite">
					{#if state?.error !== undefined}
						<p class="text-destructive text-sm">{keepProblem(state.error)}</p>
					{:else if state?.done}
						<p class="sr-only">{m.reader_kept_done()}</p>
					{/if}
					{#if rowErrors[item.id]}
						<p class="text-destructive text-sm">{m.error_failed()}</p>
					{/if}
				</div>
			</li>
		{/each}
	</ul>
	{#if moreFailed}
		<p class="text-destructive text-sm" role="alert">{m.error_failed()}</p>
	{/if}
	{#if list.next_cursor}
		<Button
			variant="outline"
			class="mt-3 min-h-11 w-full aria-disabled:opacity-50"
			aria-disabled={loadingMore}
			onclick={more}
		>
			{loadingMore ? m.loading() : moreFailed ? m.retry() : m.load_more()}
		</Button>
	{/if}
{/if}
{#if !offline}
	<a href={resolve('/links')} class="text-primary mb-4 flex min-h-11 w-fit items-center underline">
		{m.links_go()}
	</a>
{/if}

<ConfirmDialog
	open={confirmingDelete}
	title={m.link_delete_title()}
	description={m.link_delete_body()}
	action={m.item_delete_action()}
	onconfirm={() => deleting && void remove(deleting)}
	oncancel={() => (confirmingDelete = false)}
	onclosed={() => (afterDialog?.isConnected ? afterDialog : input)?.focus()}
/>
