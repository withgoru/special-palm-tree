<script lang="ts">
	import { onDestroy, onMount, tick } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { beforeNavigate, goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { track } from '#lib/analytics.svelte.js';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { addFeed, type Feed, listFeeds, problemText } from '#lib/feeds.js';
	import { takeFocus } from '#lib/focus.js';
	import { type Entry, feedKey, MAX_FILE_BYTES, type OpmlProblem, readOpml } from '#lib/opml.js';
	import { type Addition, type Removal, runImport, type Stop } from '#lib/opmlImport.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getWebhook } from '#lib/webhook.js';

	/** MAX_FEEDS_PER_USER in backend/src/core/subscribe.py. */
	const LIMIT = 20;
	/** Posts per new subscription that go to Discord (queue_recent in the backend). */
	const RECENT = 5;

	let phase = $state<'pick' | 'running' | 'done'>('pick');
	let feeds = $state<Feed[]>();
	let loadFailed = $state(false);
	let connected = $state(false);
	let entries = $state<Entry[]>();
	let skipped = $state({ duplicates: 0, unusable: 0 });
	let problem = $state<OpmlProblem | 'read'>();
	const selected = new SvelteSet<string>();
	const marked = new SvelteSet<number>();
	let confirming = $state(false);
	let additions = $state<Addition[]>([]);
	let removals = $state<Removal[]>([]);
	let stop = $state<Stop>();
	let stopping = $state(false);
	// Per removed feed: how subscribing again went.
	let restored = $state<Record<number, { busy: boolean; ok?: boolean; error?: string }>>({});
	let title = $state<HTMLHeadingElement>();
	let heading = $state<HTMLHeadingElement>();
	let startButton = $state<HTMLButtonElement | null>(null);
	let fileInput = $state<HTMLInputElement>();
	let leaving = false;

	const name = (feed: Feed) => feed.title || feed.url;
	const label = (entry: Entry) => entry.title || entry.url;

	const known = $derived(new Set((feeds ?? []).map((feed) => feedKey(feed.url) ?? feed.url)));
	const subscribed = (entry: Entry) => known.has(feedKey(entry.url) ?? entry.url);
	const fresh = $derived((entries ?? []).filter((entry) => !subscribed(entry)));
	const free = $derived(Math.max(0, LIMIT - (feeds?.length ?? 0)));
	const over = $derived(fresh.length > free);
	const capacity = $derived(free + marked.size);
	const chosen = $derived(fresh.filter((entry) => selected.has(entry.url)));
	const excess = $derived(chosen.length > capacity);
	const idle = $derived(marked.size > Math.max(0, chosen.length - free));
	const ready = $derived(chosen.length > 0 && !excess && !idle);
	const toRemove = $derived((feeds ?? []).filter((feed) => marked.has(feed.id)));
	const handled = $derived(additions.filter((one) => one.state !== 'waiting').length);

	async function load() {
		const result = await listFeeds(fetch);
		if (!result.ok) {
			if (result.error === 'unauthorized') void goto(resolve('/login'));
			else loadFailed = true;
			return;
		}
		loadFailed = false;
		feeds = result.data.feeds;
	}

	onMount(() => {
		void load();
		void getWebhook(fetch).then((result) => {
			if (result.ok) connected = result.data.webhook_status === 'ok';
		});
	});

	// Nobody sees the run of a screen that is gone: it must not go on removing.
	onDestroy(() => (leaving = true));

	beforeNavigate((navigation) => {
		if (phase !== 'running') return;
		// Leaving the app: the browser asks. Within it, this screen does.
		if (navigation.willUnload || !confirm(m.opml_leave())) navigation.cancel();
	});

	function choose(list: Entry[]) {
		selected.clear();
		marked.clear();
		// All, if they all fit; otherwise the user says which.
		const fits = list.filter((entry) => !subscribed(entry));
		if (fits.length <= free) for (const entry of fits) selected.add(entry.url);
	}

	async function read(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		entries = undefined;
		problem = undefined;
		if (!file) return;
		if (file.size > MAX_FILE_BYTES) {
			problem = 'too_large';
			return;
		}
		let bytes: Uint8Array;
		try {
			bytes = new Uint8Array(await file.arrayBuffer());
		} catch {
			problem = 'read';
			return;
		}
		// Another file was picked meanwhile.
		if (input.files?.[0] !== file) return;
		const parsed = readOpml(bytes);
		if (!parsed.ok) {
			problem = parsed.problem;
			return;
		}
		skipped = parsed;
		choose(parsed.entries);
		entries = parsed.entries;
	}

	async function start() {
		confirming = false;
		if (phase !== 'pick' || !ready) return;
		additions = chosen.map((entry) => ({ entry, state: 'waiting' }));
		removals = toRemove.map((feed) => ({ feed, state: 'waiting' }));
		restored = {};
		stop = undefined;
		stopping = false;
		phase = 'running';
		// The run works on the proxies, so that every change shows.
		const result = await runImport({
			fetcher: fetch,
			limit: LIMIT,
			additions,
			removals,
			stopped: () => stopping || leaving,
			onadded: () => track('feed_subscribe'),
			onremoved: () => track('feed_unsubscribe')
		});
		stop = result;
		phase = 'done';
		await tick();
		takeFocus(heading, document.getElementById('import-run'));
	}

	async function resubscribe(removal: Removal) {
		const { id, url } = removal.feed;
		if (restored[id]?.busy || restored[id]?.ok) return;
		restored[id] = { busy: true };
		const result = await addFeed(fetch, url);
		if (result.ok) track('feed_subscribe');
		let ok = result.ok || result.error === 'already_subscribed';
		// The answer may be lost after the subscription was made.
		if (!ok && !result.ok && result.error === '') {
			const list = await listFeeds(fetch);
			ok = list.ok && list.data.feeds.some((feed) => feed.url === url);
		}
		restored[id] = { busy: false, ok, error: ok || result.ok ? undefined : result.error };
	}

	async function again() {
		entries = undefined;
		feeds = undefined;
		phase = 'pick';
		await tick();
		title?.focus();
		void load();
	}

	const reason = (code: string) => (code === '' ? m.opml_no_answer() : problemText(code));

	function additionText({ state, error }: Addition) {
		if (state === 'added') return m.opml_added();
		if (state === 'already') return m.opml_already();
		if (state === 'failed') return m.opml_failed({ reason: reason(error ?? '') });
		return state === 'unknown' ? m.opml_unknown() : m.opml_untried();
	}

	function removalText({ state, error }: Removal) {
		if (state === 'removed') return m.opml_removed();
		if (state === 'gone') return m.opml_gone();
		if (state === 'failed') return m.opml_failed({ reason: reason(error ?? '') });
		return state === 'unknown' ? m.opml_unknown() : m.opml_kept();
	}

	const stops: Record<Stop, () => string> = {
		stopped: m.opml_stop_stopped,
		full: m.opml_stop_full,
		offline: m.opml_stop_offline,
		unauthorized: m.opml_stop_unauthorized,
		rate_limited: m.feed_error_rate,
		feed_limit_user: m.feed_error_limit_user,
		feed_limit_total: m.feed_error_limit_total
	};
</script>

<svelte:head>
	<title>{m.opml_import()} · special-palm-tree</title>
</svelte:head>

<h1 bind:this={title} tabindex="-1">{m.opml_import()}</h1>
{#if phase !== 'running'}
	<a href={resolve('/feeds')} class="text-primary flex min-h-11 w-fit items-center underline">
		{m.opml_back()}
	</a>
{/if}

{#if phase === 'pick'}
	{#if loadFailed && !feeds}
		<p class="mt-4" role="alert">{m.error_failed()}</p>
		<Button
			class="mt-4 min-h-11"
			onclick={() => {
				loadFailed = false;
				// This button is gone once pressed.
				title?.focus();
				void load();
			}}
		>
			{m.retry()}
		</Button>
	{:else if !feeds}
		<div class="mt-4 flex flex-col gap-2" aria-busy="true">
			<span class="sr-only">{m.loading()}</span>
			<Skeleton class="h-4 w-3/5" />
			<Skeleton class="h-3 w-2/5" />
		</div>
	{:else}
		<div class="mt-3 flex flex-col gap-1">
			<label for="opml-file">{m.opml_file_label()}</label>
			<input
				bind:this={fileInput}
				id="opml-file"
				type="file"
				class="file:border-input file:text-foreground min-h-11 w-full min-w-0 file:mr-3 file:min-h-11 file:rounded-lg file:border file:bg-transparent file:px-3"
				aria-describedby={problem ? 'opml-problem' : undefined}
				aria-invalid={problem !== undefined}
				onchange={read}
			/>
		</div>
		<div aria-live="polite">
			{#if problem}
				<p id="opml-problem" class="text-destructive text-sm">
					{problem === 'read' ? m.opml_problem_read() : m[`opml_problem_${problem}`]()}
				</p>
			{/if}
		</div>

		{#if entries}
			<p class="mt-3" role="status">{m.opml_room({ free })}</p>
			{#if skipped.duplicates || skipped.unusable}
				<p class="text-muted-foreground text-sm">
					{m.opml_skipped({ duplicates: skipped.duplicates, unusable: skipped.unusable })}
				</p>
			{/if}
			{#if over}
				<p class="mt-2 text-sm">{m.opml_over()}</p>
			{/if}

			<h2 class="font-heading mt-4 font-bold">{m.opml_new_heading()}</h2>
			<ul>
				{#each entries as entry (entry.url)}
					<li class="[overflow-wrap:anywhere]">
						{#if subscribed(entry)}
							<p class="py-1">
								<bdi>{label(entry)}</bdi>
								<span class="text-muted-foreground block text-sm">{m.opml_already()}</span>
							</p>
						{:else}
							<label class="flex min-h-11 items-start gap-3 py-1">
								<input
									type="checkbox"
									class="accent-primary mt-1 size-5 shrink-0"
									checked={selected.has(entry.url)}
									disabled={!selected.has(entry.url) && chosen.length >= capacity}
									onchange={(event) =>
										event.currentTarget.checked
											? selected.add(entry.url)
											: selected.delete(entry.url)}
								/>
								<span class="min-w-0">
									<bdi>{label(entry)}</bdi>
									{#if entry.title}
										<span class="text-muted-foreground block text-sm"><bdi>{entry.url}</bdi></span>
									{/if}
								</span>
							</label>
						{/if}
					</li>
				{/each}
			</ul>

			{#if over || marked.size > 0}
				<h2 class="font-heading mt-4 font-bold">{m.opml_current_heading()}</h2>
				<ul>
					{#each feeds as feed (feed.id)}
						<li class="[overflow-wrap:anywhere]">
							<label class="flex min-h-11 items-start gap-3 py-1">
								<input
									type="checkbox"
									class="accent-destructive mt-1 size-5 shrink-0"
									checked={marked.has(feed.id)}
									onchange={(event) =>
										event.currentTarget.checked ? marked.add(feed.id) : marked.delete(feed.id)}
								/>
								<span class="min-w-0">
									<bdi>{m.opml_remove_choice({ name: name(feed) })}</bdi>
									<!-- Two feeds can have one title: the address tells them apart. -->
									<bdi class="text-muted-foreground block text-sm">{feed.url}</bdi>
								</span>
							</label>
						</li>
					{/each}
				</ul>
			{/if}

			<p class="text-muted-foreground mt-4 text-sm">{m.opml_rate_hint()}</p>
			<div aria-live="polite">
				<p class="mt-1">{m.opml_selected({ add: chosen.length, remove: marked.size })}</p>
				{#if excess}
					<p class="text-destructive text-sm">{m.opml_too_many_chosen()}</p>
				{:else if idle}
					<p class="text-destructive text-sm">{m.opml_too_many_removed()}</p>
				{/if}
			</div>
			<Button
				bind:ref={startButton}
				class="mt-2 min-h-11 max-w-full whitespace-normal"
				disabled={!ready}
				onclick={() => (confirming = true)}
			>
				{m.opml_start()}
			</Button>
		{/if}
	{/if}
{:else if phase === 'running'}
	<div id="import-run" class="mt-3 flex flex-col gap-2">
		<h2 bind:this={heading} tabindex="-1" class="font-heading font-bold" aria-live="polite">
			{m.opml_progress({ done: handled, total: additions.length })}
		</h2>
		<progress
			class="accent-primary w-full"
			max={additions.length}
			value={handled}
			aria-label={m.opml_progress({ done: handled, total: additions.length })}
		></progress>
		<p class="text-muted-foreground text-sm">{m.opml_stay()}</p>
		<!-- Not disabled once pressed: it would lose the focus. -->
		<Button
			variant="outline"
			class="min-h-11 w-fit"
			aria-disabled={stopping}
			onclick={() => (stopping = true)}
		>
			{m.opml_stop()}
		</Button>
		<p class="text-sm" role="status">{stopping ? m.opml_stopping() : ''}</p>
	</div>
{:else}
	<h2 bind:this={heading} tabindex="-1" class="font-heading mt-3 font-bold">{m.opml_done()}</h2>
	<p>
		{m.opml_count({
			added: additions.filter((one) => one.state === 'added').length,
			removed: removals.filter((one) => one.state === 'removed').length
		})}
	</p>
	{#if stop}
		<p class="text-destructive mt-1" role="alert">{stops[stop]()} {m.opml_kept_rest()}</p>
		{#if stop === 'unauthorized'}
			<Button href={resolve('/login')} variant="outline" class="mt-2 min-h-11">
				{m.opml_login()}
			</Button>
		{/if}
	{/if}

	{#if removals.length > 0}
		<h2 class="font-heading mt-4 font-bold">{m.opml_removed_heading()}</h2>
		{#if removals.some((one) => one.state === 'removed' || one.state === 'unknown')}
			<p class="text-muted-foreground text-sm">{m.opml_resubscribe_hint()}</p>
		{/if}
		<ul>
			{#each removals as removal (removal.feed.id)}
				<li class="py-1 [overflow-wrap:anywhere]">
					<p><bdi>{name(removal.feed)}</bdi></p>
					<p class="text-muted-foreground text-sm">{removalText(removal)}</p>
					<div aria-live="polite">
						{#if restored[removal.feed.id]?.ok}
							<p class="text-sm">{m.opml_resubscribed()}</p>
						{:else if restored[removal.feed.id]?.error !== undefined}
							<p class="text-destructive text-sm">
								{reason(restored[removal.feed.id].error ?? '')}
							</p>
						{/if}
					</div>
					{#if removal.state === 'removed' || removal.state === 'unknown'}
						<!-- Stays after success, so that the focus is not lost. -->
						<Button
							variant="outline"
							class="mt-1 min-h-11 max-w-full whitespace-normal"
							aria-label={m.opml_resubscribe_name({ name: name(removal.feed) })}
							aria-disabled={restored[removal.feed.id]?.busy || restored[removal.feed.id]?.ok}
							onclick={() => resubscribe(removal)}
						>
							{m.opml_resubscribe()}
						</Button>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}

	<h2 class="font-heading mt-4 font-bold">{m.opml_new_heading()}</h2>
	<ul>
		{#each additions as addition (addition.entry.url)}
			<li class="py-1 [overflow-wrap:anywhere]">
				<p><bdi>{label(addition.entry)}</bdi></p>
				<p
					class="text-sm {addition.state === 'failed'
						? 'text-destructive'
						: 'text-muted-foreground'}"
				>
					{additionText(addition)}
				</p>
			</li>
		{/each}
	</ul>
	<Button variant="outline" class="mt-4 min-h-11" onclick={again}>{m.opml_again()}</Button>
{/if}

<ConfirmDialog
	open={confirming}
	title={m.opml_confirm_title({ count: chosen.length })}
	description={m.opml_confirm_add()}
	action={m.opml_confirm_action()}
	variant={toRemove.length > 0 ? 'destructive' : 'default'}
	onconfirm={() => void start()}
	oncancel={() => (confirming = false)}
	onclosed={() => (phase === 'pick' ? (startButton ?? fileInput) : heading)?.focus()}
>
	{#if toRemove.length > 0}
		<p class="text-sm">{m.opml_confirm_remove()}</p>
		<ul class="list-disc pl-5 text-sm font-bold [overflow-wrap:anywhere]">
			{#each toRemove as feed (feed.id)}
				<li>
					<bdi>{name(feed)}</bdi>
					<bdi class="text-muted-foreground block font-normal">{feed.url}</bdi>
				</li>
			{/each}
		</ul>
		<p class="text-sm">{m.opml_confirm_loss()}</p>
		<p class="text-sm">{m.opml_confirm_refill()}</p>
	{/if}
	{#if connected}
		<p class="text-sm">{m.opml_confirm_discord({ count: chosen.length * RECENT })}</p>
	{/if}
</ConfirmDialog>
