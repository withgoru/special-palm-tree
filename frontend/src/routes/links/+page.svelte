<!-- The addresses the user added by hand, apart from the posts of their feeds. -->
<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { Tabs } from 'bits-ui';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { followAccount } from '#lib/accountChange.js';
	import { type Adding, adding, type Saved } from '#lib/adding.svelte.js';
	import { track } from '#lib/analytics.svelte.js';
	import AddingRows from '#lib/components/AddingRows.svelte';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import ItemRow from '#lib/components/ItemRow.svelte';
	import Refresh from '#lib/components/Refresh.svelte';
	import LinkEditor from '#lib/components/LinkEditor.svelte';
	import UrlForm from '#lib/components/UrlForm.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { problemText } from '#lib/feeds.js';
	import { takeFocus } from '#lib/focus.js';
	import {
		catchUp,
		deleteSaved,
		domainOf,
		fillPending,
		type Item,
		type ItemPage,
		listItems,
		markAllRead,
		saveProblem,
		setRead
	} from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { pollPending } from '#lib/pending.js';
	import { Keeper } from '#lib/reader/keeper.svelte.js';
	import { remindWithout, saveNote } from '#lib/reminder.js';
	import DoubleCheck from '~icons/iconoir/double-check';

	const tabs = [
		{ value: 'unread', label: m.filter_unread },
		{ value: 'all', label: m.filter_all }
	] as const;

	// From the layout: the account the server named.
	let { data }: { data?: { account?: string } } = $props();

	let tab = $state<'unread' | 'all'>('unread');
	let list = $state<ItemPage>();
	let failed = $state(false);
	let now = $state(Date.now());
	let notice = $state('');
	// The notice is also on a row, so it is for a screen reader only.
	let unseen = $state(false);
	let rowErrors = $state<Record<number, string>>({});
	let loadingMore = $state(false);
	let moreFailed = $state(false);
	let confirming = $state(false);
	let markingAll = $state(false);
	let markFailed = $state<string>();
	let heading = $state<HTMLHeadingElement>();
	let markButton = $state<HTMLButtonElement | null>(null);
	let moreButton = $state<HTMLButtonElement | null>(null);
	// Readings of the first page that have not answered.
	let reading = 0;
	// Changes with every new list, so that a late answer for an older one is dropped.
	let generation = 0;
	// Changes only when the screen is cleared for another account: what is done for one account
	// applies to whatever list is on screen by the time it is answered.
	let epoch = 0;
	const changing: number[] = [];
	let focusNext = false;
	let address = $state('');
	let saveError = $state<string>();
	let input = $state<HTMLInputElement | null>(null);
	let deleting = $state<Item>();
	let confirmingDelete = $state(false);
	let afterDialog: HTMLElement | null = null;
	const removing: number[] = [];
	// The link whose memo and date are open.
	let editing = $state<number>();
	// Its row can be gone while its number stays.
	const editorOpen = $derived(list?.items.some((item) => item.id === editing) ?? false);

	const keeper = new Keeper(() => data?.account);

	// A date is set and nothing can be sent.
	const unsendable = $derived(
		list?.remind?.connected === false &&
			(list.remind.waiting || list.items.some((item) => item.remind_status === 'waiting'))
	);

	const title = $derived(list ? m.links_unread_title({ count: list.unread ?? 0 }) : m.nav_links());

	/** An expired session goes to the login screen, as on any change of page. */
	function signedOut(error: string) {
		if (error !== 'unauthorized') return false;
		void goto(resolve('/login'));
		return true;
	}

	const read = (cursor?: string) => listItems(fetch, 'links', undefined, cursor, tab === 'unread');

	/** Reads the first page. quiet: the list stays on screen meanwhile. False if that failed. */
	async function load(quiet = false): Promise<boolean> {
		const seen = ++generation;
		if (!quiet) {
			list = undefined;
			failed = false;
			rowErrors = {};
			markFailed = undefined;
			editing = undefined;
		}
		loadingMore = false;
		moreFailed = false;
		reading++;
		const result = await read();
		reading--;
		if (seen !== generation) return true;
		now = Date.now();
		if (result.ok) {
			list = result.data;
			failed = false;
		} else if (!signedOut(result.error)) {
			if (!list) failed = true;
			return false;
		}
		return true;
	}

	/** Signed out or another account, in another tab: nothing of the one before stays. */
	function clear() {
		epoch++;
		generation++;
		list = undefined;
		failed = loadingMore = moreFailed = markingAll = false;
		rowErrors = {};
		markFailed = editing = undefined;
		confirming = confirmingDelete = false;
		deleting = undefined;
		address = notice = '';
		saveError = undefined;
	}

	onMount(() => {
		void load();
		const clock = setInterval(() => (now = Date.now()), 60_000);
		const unfollow = followAccount(
			() => data?.account,
			clear,
			() => load()
		);
		return () => {
			clearInterval(clock);
			unfollow();
		};
	});

	// The links on screen whose pages the server has yet to read.
	const waiting = $derived(
		list?.items
			.filter((item) => item.pending)
			.map((item) => item.id)
			.join()
	);
	$effect(() => {
		if (waiting) return pollPending(refresh);
	});

	/** Fills in what was read meanwhile. The rows stay where they are. */
	async function refresh() {
		const seen = generation;
		// All links, so that one read meanwhile is found too. The new ones are on its first page.
		const result = await listItems(fetch, 'links');
		if (seen !== generation || !list) return;
		if (!result.ok) {
			signedOut(result.error);
			return;
		}
		fillPending(list.items, result.data.items);
	}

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
		const result = await read(cursor);
		if (seen !== generation || !list) return;
		loadingMore = false;
		if (!result.ok) {
			focusNext = false;
			if (!signedOut(result.error)) moreFailed = true;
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

	async function change(item: Item, value: boolean) {
		if (!list || item.read === value || changing.includes(item.id)) return;
		const seen = generation;
		const count = (by: number) => {
			if (seen === generation && list?.unread != null) list.unread = Math.max(0, list.unread + by);
		};
		changing.push(item.id);
		delete rowErrors[item.id];
		say('');
		item.read = value;
		count(value ? -1 : 1);
		const result = await setRead(fetch, item.id, value);
		changing.splice(changing.indexOf(item.id), 1);
		if (result.ok || signedOut(result.error)) return;
		// not_found: it was deleted elsewhere.
		if (result.error === 'not_found') {
			void load();
			return;
		}
		item.read = !value;
		count(value ? 1 : -1);
		rowErrors[item.id] = result.error;
	}

	function opened(item: Item) {
		track('item_open', { item_type: 'saved_url' });
		void change(item, true);
	}

	async function keepLink(item: Item) {
		const result = await keeper.press(item);
		if (result === 'unauthorized') signedOut(result);
		// The link is gone from the list.
		else if (result === 'not_found') void load(true);
	}

	function toggleEdit(item: Item) {
		if (editing === item.id) closeEditor(item.id);
		else editing = item.id;
	}

	function closeEditor(id: number) {
		editing = undefined;
		document.getElementById(`edit-${id}`)?.focus();
	}

	async function store(item: Item, memo: string, remindOn: string | null) {
		const seen = generation;
		say('');
		const result = await saveNote(fetch, item.id, memo, remindOn);
		if (!result.ok) {
			if (signedOut(result.error)) return '';
			// not_found: it was deleted elsewhere.
			if (result.error !== 'not_found') return result.error;
			void load();
			return;
		}
		const { remind, read, ...note } = result.data;
		if (seen !== generation || !list) return;
		// A new date turns a read link unread.
		if (item.read && !read && list.unread != null) list.unread += 1;
		Object.assign(item, note, { read });
		list.remind = remind;
		say(m.remind_saved());
		if (editing === item.id) closeEditor(item.id);
	}

	function choose(value: string) {
		if (value === tab) return;
		tab = value as typeof tab;
		say('');
		void load();
	}

	/** For a button that is gone once pressed: the focus goes to the heading. */
	function fromGone(run: () => unknown) {
		heading?.focus();
		void run();
	}

	function say(text: string, hidden = false) {
		notice = text;
		unseen = hidden;
	}

	function send(url: string) {
		say(m.adding_started({ site: domainOf(url) }), true);
		adding.add(url, true);
	}

	function save(event: SubmitEvent) {
		event.preventDefault();
		const url = address.trim();
		if (!url) saveError = 'blocked_url';
		else {
			address = '';
			saveError = undefined;
			send(url);
		}
		// Ready for the next address.
		input?.focus();
	}

	/** Brings a stored link, and whatever else arrived meanwhile, into the list on screen. */
	async function show() {
		// A first reading on its way may have been asked for before the link was stored.
		if (!list || reading) return load(true);
		const seen = generation;
		const result = await read();
		if (seen !== generation || !list) return;
		if (!result.ok) {
			signedOut(result.error);
			return;
		}
		now = Date.now();
		list = catchUp(list, result.data);
	}

	async function answered(result: Saved, row: Adding) {
		if (!result.ok) {
			if (signedOut(result.error)) return;
			// The answer of an earlier try may have been lost.
			if (result.error === 'already_saved') void load(true);
			const reason = saveProblem(result.error);
			say(m.adding_failed({ site: domainOf(row.url), reason }), true);
			return;
		}
		say(m.link_added());
		const focused = document.getElementById(`adding-${row.key}`)?.contains(document.activeElement);
		await show();
		if (focused) {
			await tick();
			document.getElementById(`item-${result.data.id}`)?.focus();
		}
	}

	onMount(() => adding.listen(answered));

	function retry(row: Adding) {
		say(m.adding_started({ site: domainOf(row.url) }), true);
		adding.retry(row.key);
		// Its buttons are gone.
		document.getElementById(`adding-${row.key}`)?.focus();
	}

	function edit(row: Adding) {
		address = row.url;
		saveError = undefined;
		adding.remove(row.key);
		input?.focus();
	}

	function dismiss(row: Adding) {
		adding.remove(row.key);
		input?.focus();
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
			if (!signedOut(result.error)) rowErrors[item.id] = result.error;
			return;
		}
		if (result.ok) track('item_unsave');
		say(m.item_deleted());
		await forget(item.id);
	}

	/** Takes the row of a deleted link away. */
	async function forget(id: number) {
		if (!list) return;
		const index = list.items.findIndex((item) => item.id === id);
		if (index < 0) return;
		const [gone] = list.items.splice(index, 1);
		if (!gone.read && list.unread != null) list.unread = Math.max(0, list.unread - 1);
		// More may be left than was read.
		if (!list.items.length) await load(true);
		else {
			const seen = generation;
			const remind = await remindWithout(gone, list.remind, () => listItems(fetch, 'links'));
			if (seen === generation && list) list.remind = remind;
		}
		await tick();
		const active = document.activeElement;
		if (active && active !== document.body) return;
		const next = list?.items[Math.min(index, list.items.length - 1)];
		(next ? document.getElementById(`item-${next.id}`) : heading)?.focus();
	}

	async function readAll() {
		confirming = false;
		if (!list || markingAll) return;
		markingAll = true;
		markFailed = undefined;
		say('');
		const seen = epoch;
		const result = await markAllRead(fetch, 'links', undefined, list.time);
		// Another account's screen by now: nothing to say about it.
		if (seen !== epoch) return;
		markingAll = false;
		if (!result.ok) {
			if (!signedOut(result.error)) markFailed = result.error;
			return;
		}
		say(m.marked_all());
		await load();
		// The button that had the focus is gone once nothing is unread.
		await tick();
		takeFocus(heading);
	}
</script>

<svelte:head>
	<title>{m.nav_links()} · special-palm-tree</title>
</svelte:head>

<div class="flex flex-wrap items-center justify-between gap-2">
	<h1 bind:this={heading} tabindex="-1">{title}</h1>
	<div class="-mr-3 ml-auto flex">
		<Refresh
			onrefresh={() => load(true)}
			paused={editorOpen || confirming || confirmingDelete}
		/>
		{#if (list?.unread ?? 0) > 0}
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
</div>

<UrlForm
	id="link-address"
	label={m.link_url_label()}
	submit={m.link_submit()}
	placeholder="https://"
	bind:value={address}
	bind:input
	bind:problem={saveError}
	onsubmit={save}
/>

<p class={['text-muted-foreground text-sm', unseen && 'sr-only']} role="status">{notice}</p>

{#if unsendable}
	<p class="text-warning mt-2 text-sm">{m.remind_unconnected()}</p>
	<a
		href={resolve('/settings')}
		class="text-primary flex min-h-11 w-fit items-center text-sm underline"
	>
		{m.remind_connect()}
	</a>
{/if}

{#snippet content()}
	<AddingRows rows={adding.rows} onretry={retry} onedit={edit} ondismiss={dismiss} />
	{#if failed}
		<p class="mt-4" role="alert">{m.error_failed()}</p>
		<Button class="mt-4 min-h-11" onclick={() => fromGone(load)}>{m.retry()}</Button>
	{:else if !list}
		<div class="mt-4 flex flex-col gap-4" aria-busy="true">
			<span class="sr-only">{m.loading()}</span>
			{#each [1, 2, 3, 4] as row (row)}
				<div class="flex flex-col gap-2">
					<Skeleton class="h-4 w-4/5" />
					<Skeleton class="h-3 w-2/5" />
				</div>
			{/each}
		</div>
	{:else if list.items.length === 0 && !list.next_cursor && adding.rows.length}
		<!-- What is on its way says enough. -->
	{:else if list.items.length === 0 && !list.next_cursor}
		{#if tab === 'unread'}
			<p class="mt-4">{m.links_all_read()}</p>
			<Button variant="outline" class="mt-3 min-h-11" onclick={() => fromGone(() => choose('all'))}>
				{m.links_show_all()}
			</Button>
		{:else}
			<p class="mt-4">{m.links_none()}</p>
		{/if}
	{:else}
		<ul class="mt-2 flex flex-col gap-4">
			{#each list.items as item (item.id)}
				<ItemRow
					{item}
					{now}
					error={rowErrors[item.id]}
					onopen={() => opened(item)}
					ontoggle={() => change(item, !item.read)}
					onsave={() => {}}
					ondelete={(opener) => askDelete(item, opener)}
					reader={keeper.state(item)}
					onkeep={() => keepLink(item)}
					zone={list.remind?.time_zone}
					onedit={list.remind ? () => toggleEdit(item) : undefined}
					editor={editing === item.id ? editor : undefined}
				/>
				{#snippet editor()}
					{#if list?.remind}
						<LinkEditor
							{item}
							{now}
							remind={list.remind}
							onsave={(memo, remindOn) => store(item, memo, remindOn)}
							oncancel={() => closeEditor(item.id)}
						/>
					{/if}
				{/snippet}
			{/each}
		</ul>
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

<Tabs.Root value={tab} onValueChange={choose}>
	<Tabs.List aria-label={m.filter_label()} class="-ml-2 flex flex-wrap">
		{#each tabs as { value, label } (value)}
			<Tabs.Trigger
				{value}
				class="text-muted-foreground data-[state=active]:text-foreground min-h-11 min-w-11 px-2 data-[state=active]:font-bold"
			>
				{label()}
			</Tabs.Trigger>
		{/each}
	</Tabs.List>

	{#if markFailed !== undefined}
		<p class="text-destructive text-sm" role="alert">{problemText(markFailed)}</p>
		<Button variant="outline" class="mt-1 min-h-11" onclick={() => fromGone(readAll)}>
			{m.retry()}
		</Button>
	{/if}

	{#each tabs as { value } (value)}
		<Tabs.Content {value}>
			{#if tab === value}{@render content()}{/if}
		</Tabs.Content>
	{/each}
</Tabs.Root>

<ConfirmDialog
	open={confirming}
	title={m.mark_all_title()}
	description={m.mark_all_links_body()}
	action={m.mark_all_read()}
	variant="default"
	onconfirm={readAll}
	oncancel={() => (confirming = false)}
	onclosed={() => (markButton?.isConnected ? markButton : heading)?.focus()}
/>

<ConfirmDialog
	open={confirmingDelete}
	title={m.link_delete_title()}
	description={m.link_delete_body()}
	action={m.item_delete_action()}
	onconfirm={() => deleting && void remove(deleting)}
	oncancel={() => (confirmingDelete = false)}
	onclosed={() => (afterDialog?.isConnected ? afterDialog : heading)?.focus()}
/>
