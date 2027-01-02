<!--
	One post or link of a list (design-system.md section 5). Its texts come from feeds and pages:
	never HTML.
-->
<script lang="ts">
	import type { Snippet } from 'svelte';
	import KeepIconButton from '#lib/components/KeepIconButton.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { problemText, timeText } from '#lib/feeds.js';
	import { keepProblem } from '#lib/reader/keep.js';
	import { domainOf, isNaver, type Item, saveProblem, webUrl } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { momentIn, reminderText } from '#lib/reminder.js';
	import Bell from '~icons/iconoir/bell';
	import EditPencil from '~icons/iconoir/edit-pencil';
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
		ondelete,
		reader,
		onkeep,
		onedit,
		editor,
		zone = null
	}: {
		item: Item;
		now: number;
		/** The error code of a failed change, if any. */
		error?: string;
		onopen: () => void;
		ontoggle: () => void;
		onsave: () => void;
		ondelete: (opener: HTMLElement) => void;
		/** Of this post's address. Undefined: nothing can be kept, no account is known. */
		reader?: {
			kept: boolean;
			keeping: boolean;
			/** Why it was not kept. */
			error?: string;
			/** Kept, but not saved on the server: why. */
			unsaved?: string;
			/** Kept just now. */
			done: boolean;
		};
		onkeep?: () => void;
		/** Of a link: opens or closes the editing of its memo and date. */
		onedit?: (opener: HTMLElement) => void;
		/** Shown below the row while it is edited. */
		editor?: Snippet;
		/** The time zone in which reminder dates are meant. */
		zone?: string | null;
	} = $props();

	// Below 40em only: from there on the summary is always shown.
	let expanded = $state(false);

	const url = $derived(webUrl(item.url));
	const title = $derived(item.title || url || m.item_untitled());
	// Saved by its address alone: it is deleted, not unsaved.
	const removable = $derived(item.feed_id === null && item.direct);
	// A row of the link list. It shows its domain and its description, which is never folded.
	const isLink = $derived(item.feed_id === null && item.link);
	const source = $derived(
		isLink ? domainOf(item.url) : item.feed_id === null ? m.filter_saved() : item.source
	);
	// A Naver link is not fetched, so it cannot be kept: its source is offered instead.
	const external = $derived(isLink && isNaver(item.url));
	const reminder = $derived(
		isLink ? reminderText(item, momentIn(zone, now).date, getLocale()) : ''
	);
	const toggleName = $derived(
		item.read ? m.item_mark_unread({ title }) : m.item_mark_read({ title })
	);
</script>

{#snippet keepButton(state: NonNullable<typeof reader>)}
	<!-- Of a post. One button in every state, so that it keeps the focus. -->
	<Button
		variant="ghost"
		class="text-primary relative z-10 -my-2.5 min-h-11 min-w-11 px-1 hover:bg-transparent hover:underline aria-disabled:opacity-50 dark:hover:bg-transparent"
		aria-label={state.keeping
			? m.reader_keeping_of({ title })
			: state.kept
				? m.reader_kept_of({ title })
				: m.reader_keep_of({ title })}
		aria-disabled={state.keeping}
		onclick={() => !state.keeping && onkeep?.()}
	>
		{state.keeping ? m.reader_keeping() : state.kept ? m.reader_kept() : m.reader_keep()}
	</Button>
{/snippet}

{#snippet titleText()}
	<!-- Not cut when the text is so large that few characters fit on a line. -->
	<bdi class="wide:@min-[12rem]:line-clamp-1 [overflow-wrap:anywhere] @min-[12rem]:line-clamp-2">
		{title}
	</bdi>
{/snippet}

<li id="item-{item.id}" tabindex="-1" class="flex min-h-14 flex-wrap items-start gap-2 py-1">
	<!-- The link covers the whole text column, so that it is large enough to touch. -->
	<div class="@container relative isolate min-w-0 flex-1 basis-36">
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
			<!-- Together, so that they do not wrap one below the other: their targets would overlap. -->
			<div class="flex flex-wrap items-center gap-x-2 gap-y-5">
				{#if item.summary && !isLink}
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
				{#if url && reader && !isLink}
					{@render keepButton(reader)}
				{/if}
			</div>
		</div>
		{#if isLink && url && item.title && item.title !== item.url}
			<!-- Cut on screen only: the whole address is there to be read out. -->
			<p class="text-muted-foreground truncate text-sm"><bdi>{item.url}</bdi></p>
		{/if}
		{#if item.pending}
			<p id="pending-{item.id}" class="text-muted-foreground text-sm">{m.link_pending()}</p>
		{/if}
		{#if item.summary}
			<p
				id="summary-{item.id}"
				class={[
					'text-muted-foreground text-sm [overflow-wrap:anywhere]',
					isLink ? 'line-clamp-2' : 'line-clamp-3',
					!isLink && !expanded && 'max-wide:hidden'
				]}
			>
				<bdi>{item.summary}</bdi>
			</p>
		{/if}
		{#if isLink && item.memo}
			<p
				class="bg-muted mt-1 w-fit max-w-full rounded-lg px-2 py-1 text-sm [overflow-wrap:anywhere]"
			>
				<span class="sr-only">{m.link_memo_label()}: </span><bdi>{item.memo}</bdi>
			</p>
		{/if}
		{#if reminder}
			<p
				class={[
					'mt-1 flex items-center gap-1 text-sm',
					item.remind_status === 'missed' ? 'text-warning' : 'text-primary'
				]}
			>
				<Bell class="shrink-0" aria-hidden="true" />
				{reminder}
			</p>
		{/if}
		{#if isLink && url && external}
			<!-- The page's own address, not a route of this app. -->
			<!-- eslint-disable svelte/no-navigation-without-resolve -->
			<a
				href={url}
				target="_blank"
				rel="noopener noreferrer"
				class="text-primary relative z-10 flex min-h-11 w-fit items-center px-1 text-sm font-medium hover:underline"
				aria-label={m.link_open_of({ title })}
				onclick={onopen}
				onauxclick={(event) => event.button === 1 && onopen()}
			>
				{m.link_open()}
			</a>
			<!-- eslint-enable svelte/no-navigation-without-resolve -->
		{/if}
		<div aria-live="polite">
			{#if error !== undefined}
				<p class="text-destructive text-sm">{problemText(error)}</p>
			{/if}
			{#if reader?.error !== undefined}
				<p class="text-destructive text-sm">{keepProblem(reader.error)}</p>
				<!-- A feed's own address, not a route of this app. -->
				<!-- eslint-disable svelte/no-navigation-without-resolve -->
				<a
					href={url}
					target="_blank"
					rel="noopener noreferrer"
					class="text-primary relative z-10 flex min-h-11 w-fit items-center text-sm underline"
					onclick={onopen}
				>
					{m.reader_original()}
				</a>
				<!-- eslint-enable svelte/no-navigation-without-resolve -->
			{:else if reader?.unsaved !== undefined}
				<p class="text-warning text-sm">
					{m.reader_not_bookmarked()}
					{saveProblem(reader.unsaved)}
				</p>
			{:else if reader?.done}
				<p class="sr-only">{m.reader_kept_done()}</p>
			{/if}
		</div>
	</div>
	<!-- One group, which goes below the text when large text leaves no room beside it. -->
	<div class="-mr-3 ml-auto flex flex-wrap items-start justify-end gap-2">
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
		{#if isLink && onedit}
			<Button
				id="edit-{item.id}"
				variant="ghost"
				size="icon-lg"
				class="text-muted-foreground -ml-2 min-h-11 min-w-11"
				aria-label={m.link_edit_of({ title })}
				title={m.link_edit_of({ title })}
				aria-expanded={editor !== undefined}
				onclick={(event: MouseEvent) => onedit(event.currentTarget as HTMLElement)}
			>
				<EditPencil class="size-5" aria-hidden="true" />
			</Button>
		{/if}
		<!-- A Naver link is not fetched, so it cannot be kept. -->
		{#if isLink && url && reader && !external}
			<KeepIconButton
				{title}
				class="-ml-2"
				kept={reader.kept}
				keeping={reader.keeping}
				pendingId={item.pending ? `pending-${item.id}` : undefined}
				onpress={() => onkeep?.()}
			/>
		{/if}
		{#if removable}
			<Button
				variant="ghost"
				size="icon-lg"
				class="text-muted-foreground -ml-2 min-h-11 min-w-11"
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
				class="text-muted-foreground -ml-2 min-h-11 min-w-11"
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
	</div>
	{@render editor?.()}
</li>
