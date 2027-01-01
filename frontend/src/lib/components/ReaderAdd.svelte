<!--
	A link put into the Reader: it is saved on the server first, and kept on this device only when
	its button is pressed. A failure to keep leaves it saved.
-->
<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { Adder, type Adding, type Saved } from '#lib/adding.svelte.js';
	import { track } from '#lib/analytics.svelte.js';
	import AddingRows from '#lib/components/AddingRows.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import UrlForm from '#lib/components/UrlForm.svelte';
	import { takeFocus } from '#lib/focus.js';
	import { alreadySaved, domainOf, isNaver, listItems, saveProblem, webUrl } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { pollPending } from '#lib/pending.js';
	import { keep, keepProblem } from '#lib/reader/keep.js';
	import { keptArticles, soon, watch } from '#lib/reader/store.js';

	let {
		account,
		offline,
		onretry,
		listed = $bindable(false)
	}: {
		/** Of this device's articles. Undefined: none is known, nothing can be kept. */
		account?: string;
		offline: boolean;
		/** Asks the server again. Only when the device has a network but the server gave no answer. */
		onretry?: () => Promise<unknown>;
		/** Whether anything added shows. */
		listed?: boolean;
	} = $props();

	interface Link {
		id: number;
		/** As the server stores it. */
		url: string;
		/** Empty if only the address is known. */
		title: string;
		/** The server has yet to read its page. */
		pending: boolean;
	}

	let address = $state('');
	let problem = $state<string>();
	let notice = $state('');
	// The notice is also on a row, so it is for a screen reader only.
	let unseen = $state(false);
	let links = $state<Link[]>([]);
	let input = $state<HTMLInputElement | null>(null);
	// The id of each kept article by its address.
	const kept = new SvelteMap<string, string>();
	let keeping = $state<number>();
	let errors = $state<Record<number, string>>({});
	let justKept = $state<number>();
	let retrying = $state(false);
	let retryFailed = $state(false);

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

	const rows = $derived(
		links.map((link) => ({ link, title: link.title || link.url, done: kept.has(link.url) }))
	);

	async function readKept() {
		const asked = account;
		const found = asked ? await soon(() => keptArticles(asked), 2000) : undefined;
		if (asked !== account) return;
		kept.clear();
		for (const [url, id] of found ?? []) kept.set(url, id);
	}

	/** Signed out or another account: the links were that of the one before. */
	function clear() {
		links = [];
		adder.clear();
		errors = {};
		address = notice = '';
		problem = undefined;
		kept.clear();
	}

	// The account these links belong to. One that only appears takes nothing away.
	let owner: string | undefined;
	$effect(() => {
		if (owner !== undefined && account !== owner) clear();
		owner = account;
		void readKept();
	});

	onMount(() =>
		watch((change) => {
			if (change.account !== undefined && change.account !== account) clear();
			else void readKept();
		})
	);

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
			adder.add(url);
		}
		// Ready for the next address.
		input?.focus();
	}

	async function answered(result: Saved, row: Adding) {
		const found = alreadySaved(result);
		let link: Link;
		if (result.ok) {
			track('url_save');
			const { id, url, title, pending } = result.data;
			link = { id, url, title: title === url ? '' : title, pending };
			say(m.url_saved());
		} else if (found) {
			// The answer does not say how far it is: the list does.
			link = { ...found, title: '', pending: true };
			say(saveProblem('already_saved'));
		} else {
			if (result.error === 'unauthorized') return void goto(resolve('/login'));
			const reason = saveProblem(result.error);
			say(m.adding_failed({ site: domainOf(row.url), reason }), true);
			return result.error;
		}
		const focused = document.getElementById(`adding-${row.key}`)?.contains(document.activeElement);
		// A title that is known already stays.
		const before = links.find((each) => each.id === link.id);
		links = [
			{ ...link, title: link.title || before?.title || '' },
			...links.filter((each) => each !== before)
		];
		if (found) void refresh();
		if (focused) {
			await tick();
			document.getElementById(`added-${link.id}`)?.focus();
		}
	}

	// The added links whose pages the server has yet to read.
	const waiting = $derived(
		links
			.filter((link) => link.pending)
			.map((link) => link.id)
			.join()
	);
	$effect(() => {
		if (waiting) return pollPending(refresh);
	});

	/** Fills in the titles read meanwhile. */
	async function refresh() {
		const asked = account;
		// One added while the list is read may not be in it.
		const ids = links.filter((link) => link.pending).map((link) => link.id);
		const result = await listItems(fetch, 'links');
		if (asked !== account) return;
		if (!result.ok) {
			if (result.error === 'unauthorized') void goto(resolve('/login'));
			return;
		}
		const fresh = new Map(result.data.items.map((item) => [item.id, item]));
		links = links.map((link) => {
			if (!ids.includes(link.id)) return link;
			const found = fresh.get(link.id);
			// Not among the newest: deleted, or saved long ago.
			if (!found) return { ...link, pending: false };
			if (found.pending) return link;
			const { url, title } = found;
			return { ...link, url, title: title === url ? '' : title, pending: false };
		});
	}

	const adder = new Adder(false, answered);
	$effect(() => {
		listed = links.length > 0 || adder.rows.length > 0;
	});

	function resend(row: Adding) {
		if (offline) return;
		say(m.adding_started({ site: domainOf(row.url) }), true);
		adder.retry(row.key);
		// Its buttons are gone.
		document.getElementById(`adding-${row.key}`)?.focus();
	}

	function edit(row: Adding) {
		address = row.url;
		problem = undefined;
		adder.remove(row.key);
		input?.focus();
	}

	function dismiss(row: Adding) {
		adder.remove(row.key);
		input?.focus();
	}

	async function keepLink(link: Link) {
		const asked = account;
		if (!asked || offline) return;
		const id = kept.get(link.url);
		if (id !== undefined) {
			// eslint-disable-next-line svelte/no-navigation-without-resolve -- built with resolve()
			void goto(`${resolve('/reader')}?item=${encodeURIComponent(id)}`);
			return;
		}
		// Its address would become the title of the kept article.
		if (link.pending) return;
		// The server takes one at a time.
		if (keeping !== undefined) {
			errors[link.id] = 'reader_busy';
			return;
		}
		delete errors[link.id];
		justKept = undefined;
		keeping = link.id;
		const { id: itemId, url, title } = link;
		const result = await keep(fetch, asked, { id: itemId, url, title, source: '' });
		keeping = undefined;
		if (asked !== account) return;
		if (!result.ok) {
			if (result.error === 'unauthorized') void goto(resolve('/login'));
			else errors[link.id] = result.error;
			return;
		}
		kept.set(link.url, result.id);
		justKept = link.id;
		track('reader_save');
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

{#if links.length || adder.rows.length}
	<h2 id="reader-added" class="text-muted-foreground mt-1 text-[0.8125rem]">
		{m.reader_add_list()}
	</h2>
	<AddingRows rows={adder.rows} onretry={resend} onedit={edit} ondismiss={dismiss} />
	<ul class="flex flex-col gap-1" aria-labelledby="reader-added">
		{#each rows as { link, title, done } (link.id)}
			<li id="added-{link.id}" tabindex="-1" class="min-w-0 py-1">
				<bdi class="font-heading block text-[0.9375rem] font-semibold [overflow-wrap:anywhere]">
					{title}
				</bdi>
				{#if link.title}
					<p class="text-muted-foreground truncate text-sm" title={link.url}>
						<bdi>{link.url}</bdi>
					</p>
				{/if}
				{#if link.pending}
					<p id="added-pending-{link.id}" class="text-muted-foreground text-sm">
						{m.link_pending()}
					</p>
				{/if}
				<div class="flex flex-wrap items-center gap-x-3">
					<span class="text-muted-foreground text-sm">{m.nav_links()}</span>
					<!-- A Naver link is not fetched, so it cannot be kept. -->
					{#if account && !isNaver(link.url)}
						<!-- One button in every state, so that it keeps the focus. -->
						<Button
							variant="ghost"
							class="text-primary min-h-11 min-w-11 px-1 hover:bg-transparent hover:underline aria-disabled:opacity-50 dark:hover:bg-transparent"
							aria-label={keeping === link.id
								? m.reader_keeping_of({ title })
								: done
									? m.reader_kept_of({ title })
									: m.reader_keep_of({ title })}
							aria-disabled={keeping === link.id || ((offline || link.pending) && !done)}
							aria-describedby={link.pending ? `added-pending-${link.id}` : undefined}
							onclick={() => keeping !== link.id && keepLink(link)}
						>
							{keeping === link.id ? m.reader_keeping() : done ? m.reader_kept() : m.reader_keep()}
						</Button>
					{/if}
					{#if webUrl(link.url)}
						<!-- The page's own address, not a route of this app. -->
						<!-- eslint-disable svelte/no-navigation-without-resolve -->
						<a
							href={webUrl(link.url)}
							target="_blank"
							rel="noopener noreferrer"
							class="text-primary flex min-h-11 items-center text-sm font-medium hover:underline"
							aria-label={m.link_open_of({ title })}
						>
							{m.link_open()}
						</a>
						<!-- eslint-enable svelte/no-navigation-without-resolve -->
					{/if}
				</div>
				<div aria-live="polite">
					{#if errors[link.id] !== undefined}
						<p class="text-destructive text-sm">{keepProblem(errors[link.id])}</p>
					{:else if justKept === link.id}
						<p class="sr-only">{m.reader_kept_done()}</p>
					{/if}
				</div>
			</li>
		{/each}
	</ul>
	<a href={resolve('/links')} class="text-primary mb-4 flex min-h-11 w-fit items-center underline">
		{m.links_go()}
	</a>
{/if}
