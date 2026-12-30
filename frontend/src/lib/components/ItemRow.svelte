<!-- One post of the list (design-system.md section 5). Its texts come from feeds: never HTML. -->
<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { problemText, timeText } from '#lib/feeds.js';
	import { type Item, webUrl } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import CheckCircle from '~icons/iconoir/check-circle';
	import Circle from '~icons/iconoir/circle';

	let {
		item,
		now,
		error,
		onopen,
		ontoggle
	}: {
		item: Item;
		now: number;
		/** The error code of a failed change, if any. */
		error?: string;
		onopen: () => void;
		ontoggle: () => void;
	} = $props();

	const url = $derived(webUrl(item.url));
	const title = $derived(item.title || url || m.item_untitled());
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
	<div class="@container relative min-w-0 flex-1">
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
		<p class="text-muted-foreground text-sm [overflow-wrap:anywhere]">
			{#if !item.read}<span class="sr-only">{m.item_unread()}. </span>{/if}
			<bdi>{item.source}</bdi> · {timeText(item.time, now, getLocale())}
		</p>
		{#if item.summary}
			<p class="text-muted-foreground max-wide:hidden line-clamp-1 text-sm">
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
		class="text-muted-foreground -mr-3 min-h-11 min-w-11"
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
</li>
