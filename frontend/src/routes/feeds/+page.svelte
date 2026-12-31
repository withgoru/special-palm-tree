<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { track } from '#lib/analytics.svelte.js';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { Switch } from '#lib/components/ui/switch/index.js';
	import {
		addFeed,
		type Feed,
		listFeeds,
		problemText,
		removeFeed,
		resumeFeed,
		setNotify,
		timeText
	} from '#lib/feeds.js';
	import { writeOpml } from '#lib/opml.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { getWebhook } from '#lib/webhook.js';
	import Plus from '~icons/iconoir/plus';
	import Refresh from '~icons/iconoir/refresh';
	import Trash from '~icons/iconoir/trash';
	import Warning from '~icons/iconoir/warning-triangle';

	/** MAX_FEEDS_PER_USER in backend/src/core/subscribe.py. */
	const LIMIT = 20;
	/** How often pending feeds are read again. */
	const POLL_MS = 10_000;

	let feeds = $state<Feed[]>();
	let loadFailed = $state(false);
	let now = $state(Date.now());
	// undefined: the user has not chosen, so the field is open when there are no feeds.
	let chosen = $state<boolean>();
	let address = $state('');
	let adding = $state(false);
	let addError = $state<string>();
	let notice = $state('');
	let working = $state<number[]>([]);
	// The value asked for, while its request runs.
	let switching = $state<Record<number, boolean>>({});
	// Unknown until read: the note about connecting shows only when it is certain.
	let connected = $state<boolean>();
	let rowErrors = $state<Record<number, { code: string; retry: () => void }>>({});
	let removing = $state<Feed>();
	let confirming = $state(false);
	let addButton = $state<HTMLButtonElement | null>(null);
	let addInput = $state<HTMLInputElement | null>(null);
	let afterDialog: HTMLElement | null = null;
	let title = $state<HTMLHeadingElement>();
	// Changes with every change made here, so that an older reading does not undo it.
	let version = 0;

	const open = $derived(chosen ?? feeds?.length === 0);
	const pending = $derived(feeds?.some((feed) => feed.status === 'pending') ?? false);
	const heading = $derived(
		feeds ? m.feeds_count({ count: feeds.length, limit: LIMIT }) : m.nav_feeds()
	);
	const name = (feed: Feed) => feed.title || feed.url;

	/** An expired session goes to the login screen, as on any change of page. */
	function signedOut(error: string) {
		if (error !== 'unauthorized') return false;
		void goto(resolve('/login'));
		return true;
	}

	async function load() {
		const seen = version;
		const result = await listFeeds(fetch);
		now = Date.now();
		if (!result.ok) {
			if (!signedOut(result.error)) loadFailed = true;
			return;
		}
		loadFailed = false;
		if (seen === version) feeds = result.data.feeds;
	}

	onMount(() => {
		void load();
		void getWebhook(fetch).then((result) => {
			if (result.ok) connected = result.data.webhook_status === 'ok';
		});
		const clock = setInterval(() => (now = Date.now()), 60_000);
		return () => clearInterval(clock);
	});

	$effect(() => {
		if (!pending) return;
		let timer: ReturnType<typeof setTimeout>;
		let stopped = false;
		const next = () => {
			timer = setTimeout(async () => {
				if (document.visibilityState === 'visible') await load();
				if (!stopped) next();
			}, POLL_MS);
		};
		next();
		return () => {
			stopped = true;
			clearTimeout(timer);
		};
	});

	function download() {
		const file = new Blob([writeOpml(feeds ?? [])], { type: 'text/x-opml' });
		const link = document.createElement('a');
		link.href = URL.createObjectURL(file);
		link.download = 'special-palm-tree.opml';
		document.body.append(link);
		link.click();
		link.remove();
		// Some browsers read the file after the click returns.
		setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
	}

	async function toggle() {
		// Closing would hide how a pending addition ends.
		if (adding && open) return;
		chosen = !open;
		addError = undefined;
		await tick();
		if (chosen) addInput?.focus();
		else addButton?.focus();
	}

	function onkeydown(event: KeyboardEvent) {
		if (event.key === 'Escape' && !event.isComposing) void toggle();
	}

	function put(feed: Feed) {
		version++;
		const list = feeds ?? [];
		feeds = list.some(({ id }) => id === feed.id)
			? list.map((old) => (old.id === feed.id ? feed : old))
			: [...list, feed];
	}

	async function add(event: SubmitEvent) {
		event.preventDefault();
		if (adding) return;
		notice = '';
		const url = address.trim();
		if (!url) {
			addError = 'blocked_url';
			addInput?.focus();
			return;
		}
		adding = true;
		// Stays open on failure, even if a reading then finds the first feed.
		chosen = true;
		addError = undefined;
		const result = await addFeed(fetch, url);
		adding = false;
		if (!result.ok) {
			if (signedOut(result.error)) return;
			addError = result.error;
			// The list here is behind: another tab added it, or the answer of an earlier try was lost.
			if (result.error === 'already_subscribed') void load();
			await tick();
			addInput?.focus();
			return;
		}
		track('feed_subscribe');
		put(result.data);
		address = '';
		chosen = false;
		notice = m.feed_added();
		await tick();
		addButton?.focus();
	}

	function start(id: number) {
		delete rowErrors[id];
		working.push(id);
		notice = '';
	}

	function done(id: number) {
		working = working.filter((other) => other !== id);
	}

	/** A button that was disabled while its request ran has lost the focus. */
	async function refocus(id: string) {
		await tick();
		const active = document.activeElement;
		if (!active || active === document.body) document.getElementById(id)?.focus();
	}

	/** The feed is no longer subscribed: take its row away. */
	async function drop(id: number, text: string) {
		version++;
		feeds = feeds?.filter((feed) => feed.id !== id);
		// With no feed left, the field opens again.
		if (feeds?.length === 0 && !adding) chosen = undefined;
		notice = text;
		await tick();
		addButton?.focus();
	}

	function ask(feed: Feed, opener: HTMLElement) {
		removing = feed;
		afterDialog = opener;
		confirming = true;
	}

	async function remove(feed: Feed) {
		confirming = false;
		if (working.includes(feed.id)) return;
		start(feed.id);
		const result = await removeFeed(fetch, feed.id);
		done(feed.id);
		// not_found: it is already gone.
		if (!result.ok && result.error !== 'not_found') {
			if (signedOut(result.error)) return;
			rowErrors[feed.id] = { code: result.error, retry: () => void remove(feed) };
			await refocus(`remove-${feed.id}`);
			return;
		}
		if (result.ok) track('feed_unsubscribe');
		await drop(feed.id, m.feed_removed());
	}

	async function resume(feed: Feed) {
		if (working.includes(feed.id)) return;
		start(feed.id);
		const result = await resumeFeed(fetch, feed.id);
		done(feed.id);
		if (result.ok) {
			put(result.data);
			await tick();
			document.getElementById(`feed-${feed.id}`)?.focus();
			return;
		}
		if (signedOut(result.error)) return;
		if (result.error === 'not_found') {
			await drop(feed.id, m.feed_gone());
			return;
		}
		rowErrors[feed.id] = { code: result.error, retry: () => void resume(feed) };
		if (result.error === 'not_stopped') {
			notice = problemText(result.error);
			await load();
		}
		// The button is gone if the feed turned out not to be stopped.
		const stopped = feeds?.find(({ id }) => id === feed.id)?.status === 'stopped';
		await refocus(stopped ? `resume-${feed.id}` : `feed-${feed.id}`);
	}

	async function notify(feed: Feed, on: boolean) {
		const { id } = feed;
		if (id in switching) return;
		switching[id] = on;
		delete rowErrors[id];
		notice = '';
		const result = await setNotify(fetch, id, on);
		if (result.ok) {
			track('notify_toggle', { state: on ? 'on' : 'off' });
			put(result.data);
		} else {
			if (signedOut(result.error)) return;
			if (result.error === 'not_found') {
				delete switching[id];
				await drop(id, m.feed_gone());
				return;
			}
			rowErrors[id] = { code: result.error, retry: () => void notify(feed, on) };
			// The answer may be lost after the change: show what is saved.
			version++;
			await load();
		}
		delete switching[id];
	}
</script>

<svelte:head>
	<title>{m.nav_feeds()} · special-palm-tree</title>
</svelte:head>

<div class="flex flex-wrap items-center justify-between gap-2">
	<h1 bind:this={title} tabindex="-1">{heading}</h1>
	{#if feeds}
		<Button
			bind:ref={addButton}
			variant="ghost"
			size="icon-lg"
			class="ml-auto min-h-11 min-w-11"
			aria-label={m.feed_add()}
			title={m.feed_add()}
			aria-expanded={open}
			aria-controls={open ? 'add-feed' : undefined}
			onclick={toggle}
		>
			<Plus class="size-5" aria-hidden="true" />
		</Button>
	{/if}
</div>

{#if feeds && open}
	<form id="add-feed" class="mt-3 flex flex-col gap-1" novalidate onsubmit={add}>
		<label for="feed-url">{m.feed_url_label()}</label>
		<div class="flex flex-wrap gap-2">
			<div class="min-w-[min(100%,14rem)] flex-1">
				<Input
					bind:ref={addInput}
					bind:value={address}
					id="feed-url"
					type="url"
					autocomplete="off"
					autocapitalize="off"
					spellcheck="false"
					enterkeyhint="send"
					required
					readonly={adding}
					aria-invalid={addError !== undefined}
					aria-describedby={addError === undefined ? undefined : 'feed-url-error'}
					oninput={() => (addError = undefined)}
					{onkeydown}
				/>
			</div>
			<Button
				type="submit"
				class="min-h-11 flex-auto px-4 text-base sm:flex-none"
				disabled={adding}
			>
				{addError === '' ? m.retry() : m.feed_submit()}
			</Button>
		</div>
		<div aria-live="polite">
			{#if adding}
				<p class="text-muted-foreground text-sm">{m.feed_checking()}</p>
			{:else if addError !== undefined}
				<p id="feed-url-error" class="text-destructive text-sm">{problemText(addError)}</p>
			{/if}
		</div>
	</form>
{/if}

<p class="text-muted-foreground text-sm" role="status">{notice}</p>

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
	<div class="mt-4 flex flex-col gap-4" aria-busy="true">
		<span class="sr-only">{m.loading()}</span>
		{#each [1, 2, 3] as row (row)}
			<div class="flex flex-col gap-2">
				<Skeleton class="h-4 w-3/5" />
				<Skeleton class="h-3 w-2/5" />
			</div>
		{/each}
	</div>
{:else if feeds.length === 0}
	<p class="mt-4">{m.feeds_empty()}</p>
	<p class="text-muted-foreground mt-3 text-sm">{m.start_discord_why()}</p>
	<Button href={resolve('/settings')} variant="outline" class="mt-2 min-h-11">
		{m.start_discord()}
	</Button>
{:else}
	<p class="text-muted-foreground text-sm">
		{m.feed_notify_hint()}
		{#if connected === false}
			<a href={resolve('/settings')} class="text-primary underline">
				{m.feed_notify_unconnected()}
			</a>
		{/if}
	</p>
	<ul class="mt-3 flex flex-col gap-2">
		{#each feeds as feed (feed.id)}
			<li id="feed-{feed.id}" tabindex="-1" class="flex min-h-14 flex-wrap items-start gap-2 py-1">
				<div class="min-w-0 flex-1 basis-36 [overflow-wrap:anywhere]">
					<p class="font-heading text-[0.9375rem] font-semibold">
						<bdi>{name(feed)}</bdi>
					</p>
					{#if feed.status === 'pending'}
						<p class="text-muted-foreground text-sm">{m.feed_pending()}</p>
					{:else if feed.status === 'ok'}
						<p class="text-muted-foreground text-sm">
							{feed.last_success_at === null
								? m.feed_ok()
								: m.feed_checked({ time: timeText(feed.last_success_at, now, getLocale()) })}
						</p>
					{:else if feed.status === 'error'}
						<p class="text-destructive flex items-start gap-1 text-sm">
							<Warning class="mt-1 shrink-0" aria-hidden="true" />
							<span>{m.feed_failing()} {problemText(feed.last_error ?? 'failed')}</span>
						</p>
					{:else}
						<p class="text-warning flex items-start gap-1 text-sm">
							<Warning class="mt-1 shrink-0" aria-hidden="true" />
							<span>{m.feed_stopped()}</span>
						</p>
						<Button
							id="resume-{feed.id}"
							variant="outline"
							class="mt-1 min-h-11 max-w-full whitespace-normal"
							aria-label={m.feed_resume_name({ name: name(feed) })}
							disabled={working.includes(feed.id)}
							onclick={() => resume(feed)}
						>
							<Refresh aria-hidden="true" />
							{m.feed_resume()}
						</Button>
						<p class="text-muted-foreground mt-1 text-sm">{m.feed_resume_hint()}</p>
					{/if}
					<div aria-live="polite">
						{#if rowErrors[feed.id]}
							<p class="text-destructive text-sm">{problemText(rowErrors[feed.id].code)}</p>
							{#if rowErrors[feed.id].code === ''}
								<Button
									variant="outline"
									class="mt-1 min-h-11"
									onclick={() => {
										// This button is gone once pressed.
										document.getElementById(`feed-${feed.id}`)?.focus();
										rowErrors[feed.id].retry();
									}}
								>
									{m.retry()}
								</Button>
							{/if}
						{/if}
					</div>
				</div>
				<div class="-mr-3 ml-auto flex items-start gap-2">
					<Switch
						aria-label={m.feed_notify_name({ name: name(feed) })}
						bind:checked={() => switching[feed.id] ?? feed.notify, (on) => void notify(feed, on)}
					/>
					<Button
						id="remove-{feed.id}"
						variant="ghost"
						size="icon-lg"
						class="text-muted-foreground min-h-11 min-w-11"
						aria-label={m.feed_remove_name({ name: name(feed) })}
						title={m.feed_remove_name({ name: name(feed) })}
						disabled={working.includes(feed.id)}
						onclick={(event: MouseEvent) => ask(feed, event.currentTarget as HTMLElement)}
					>
						<Trash class="size-5" aria-hidden="true" />
					</Button>
				</div>
			</li>
		{/each}
	</ul>
{/if}

{#if feeds}
	<section class="mt-6" aria-labelledby="opml-title">
		<h2 id="opml-title" class="font-heading font-bold">{m.opml_title()}</h2>
		<div class="mt-2 flex flex-wrap gap-2">
			<Button
				href={resolve('/feeds/import')}
				variant="outline"
				class="min-h-11 max-w-full whitespace-normal"
			>
				{m.opml_import()}
			</Button>
			{#if feeds.length > 0}
				<Button
					variant="outline"
					class="min-h-11 max-w-full whitespace-normal"
					aria-describedby="opml-note"
					onclick={download}
				>
					{m.opml_export()}
				</Button>
			{/if}
		</div>
		{#if feeds.length > 0}
			<p id="opml-note" class="text-muted-foreground mt-2 text-sm">{m.opml_export_note()}</p>
		{/if}
	</section>
{/if}

<ConfirmDialog
	open={confirming}
	title={removing ? m.feed_remove_title({ name: name(removing) }) : ''}
	description={m.feed_remove_body()}
	action={m.feed_remove()}
	onconfirm={() => removing && void remove(removing)}
	oncancel={() => (confirming = false)}
	onclosed={() => (afterDialog?.isConnected ? afterDialog : addButton)?.focus()}
/>
