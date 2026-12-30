<!-- One post of the list (design-system.md section 5). Its texts come from feeds: never HTML. -->
<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { problemText, timeText } from '#lib/feeds.js';
	import { type Item, webUrl } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import CheckCircle from '~icons/iconoir/check-circle';
	import Circle from '~icons/iconoir/circle';
	import NavArrowDown from '~icons/iconoir/nav-arrow-down';
	import NavArrowUp from '~icons/iconoir/nav-arrow-up';
	import Bookmark from '~icons/iconoir/bookmark';
	import BookmarkSolid from '~icons/iconoir/bookmark-solid';
	import Trash from '~icons/iconoir/trash';

	let {
		item,
		now,
		error,
		onopen,
		ontoggle,
		onsave,
		ondelete
	}: {
		item: Item;
		now: number;
		/** The error code of a failed change, if any. */
		error?: string;
		onopen: () => void;
		ontoggle: () => void;
		onsave: () => void;
		ondelete: (opener: HTMLElement) => void;
	} = $props();

	// Below 40em only: from there on the summary is always shown.
	let expanded = $state(false);

	const url = $derived(webUrl(item.url));
	const title = $derived(item.title || url || m.item_untitled());
	// Saved by its address alone: it is deleted, not unsaved.
	const removable = $derived(item.feed_id === null && item.direct);
	const source = $derived(item.feed_id === null ? m.filter_saved() : item.source);
	const toggleName = $derived(
		item.read ? m.item_mark_unread({ title }) : m.item_mark_read({ title })
	);
</script>

{#snippet titleText()}
	<!-- Not cut when the text is so large that few characters fit on a line. -->
	<bdi class="wide:@min-[12rem]:line-clamp-1 [overflow-wrap:anywhere] @min-[12rem]:line-clamp-2">
		{title}
	</bdi>
{/snippet}

<li id="item-{item.id}" tabindex="-1" class="flex min-h-14 items-start gap-2 py-1">
	<!-- The link covers the whole text column, so that it is large enough to touch. -->
	<div class="@container relative isolate min-w-0 flex-1">
		<div
			class={[
				'font-heading text-[0.9375rem]',
				item.read ? 'text-muted-foreground font-normal' : 'font-semibold'
			]}
		>
			{#if url}
				<!-- A feed's own address, not a route of this app. -->
				<!-- eslint-disable svelte/no-navigation-without-resolve -->
				<a
					href={url}
					target="_blank"
					rel="noopener noreferrer"
					class="block after:absolute after:inset-0"
					onclick={onopen}
					onauxclick={(event) => event.button === 1 && onopen()}
				>
					{@render titleText()}
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			{:else}
				{@render titleText()}
			{/if}
		</div>
		<div class="flex flex-wrap items-center gap-x-2">
			<p class="text-muted-foreground text-sm [overflow-wrap:anywhere]">
				{#if !item.read}<span class="sr-only">{m.item_unread()}. </span>{/if}
				<bdi>{source}</bdi> · {timeText(item.time, now, getLocale())}
			</p>
			{#if item.summary}
				<!-- Above the link's area. The negative margin keeps the line low and the target large. -->
				<Button
					variant="ghost"
					class="text-muted-foreground wide:hidden relative z-10 -my-2.5 min-h-11 min-w-11 px-1 hover:bg-transparent aria-expanded:bg-transparent aria-expanded:text-muted-foreground dark:hover:bg-transparent"
					aria-label={m.item_summary_of({ title })}
					aria-expanded={expanded}
					aria-controls="summary-{item.id}"
					onclick={() => (expanded = !expanded)}
				>
					{m.item_summary()}
					{#if expanded}
						<NavArrowUp aria-hidden="true" />
					{:else}
						<NavArrowDown aria-hidden="true" />
					{/if}
				</Button>
			{/if}
		</div>
		{#if item.summary}
			<p
				id="summary-{item.id}"
				class={[
					'text-muted-foreground line-clamp-3 text-sm [overflow-wrap:anywhere]',
					!expanded && 'max-wide:hidden'
				]}
			>
				<bdi>{item.summary}</bdi>
			</p>
		{/if}
		<div aria-live="polite">
			{#if error !== undefined}
				<p class="text-destructive text-sm">{problemText(error)}</p>
			{/if}
		</div>
	</div>
	<Button
		variant="ghost"
		size="icon-lg"
		class="text-muted-foreground min-h-11 min-w-11"
		aria-label={toggleName}
		title={toggleName}
		onclick={ontoggle}
	>
		{#if item.read}
			<CheckCircle class="size-5" aria-hidden="true" />
		{:else}
			<Circle class="size-5" aria-hidden="true" />
		{/if}
	</Button>
	{#if removable}
		<Button
			variant="ghost"
			size="icon-lg"
			class="text-muted-foreground -mr-3 -ml-2 min-h-11 min-w-11"
			aria-label={m.item_delete({ title })}
			title={m.item_delete({ title })}
			onclick={(event: MouseEvent) => ondelete(event.currentTarget as HTMLElement)}
		>
			<Trash class="size-5" aria-hidden="true" />
		</Button>
	{:else}
		<Button
			variant="ghost"
			size="icon-lg"
			class="text-muted-foreground -mr-3 -ml-2 min-h-11 min-w-11"
			aria-label={m.item_save({ title })}
			title={m.item_save({ title })}
			aria-pressed={item.saved_id !== null}
			onclick={(event: MouseEvent) =>
				item.saved_id !== null && item.direct
					? ondelete(event.currentTarget as HTMLElement)
					: onsave()}
		>
			{#if item.saved_id === null}
				<Bookmark class="size-5" aria-hidden="true" />
			{:else}
				<BookmarkSolid class="size-5" aria-hidden="true" />
			{/if}
		</Button>
	{/if}
</li>
