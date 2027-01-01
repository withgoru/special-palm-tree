<!-- The field for a page's address with its button, and why it was not saved. -->
<script lang="ts">
	import type { Snippet } from 'svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { saveProblem } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';

	let {
		id,
		label,
		submit,
		value = $bindable(),
		input = $bindable(null),
		problem = $bindable(),
		saving,
		placeholder,
		disabled = false,
		describedby,
		onsubmit,
		status,
		children
	}: {
		id: string;
		label: string;
		submit: string;
		value: string;
		input?: HTMLInputElement | null;
		/** The error code of the last try. */
		problem?: string;
		saving: boolean;
		placeholder?: string;
		disabled?: boolean;
		/** The id of what says why nothing can be saved. */
		describedby?: string;
		onsubmit: (event: SubmitEvent) => void;
		/** Why nothing can be saved: shown while disabled. */
		status?: Snippet;
		children?: Snippet;
	} = $props();
</script>

<form class="mt-3 flex flex-col gap-1" novalidate {onsubmit}>
	<label for={id}>{label}</label>
	<div class="flex flex-wrap gap-2">
		<div class="min-w-[min(100%,14rem)] flex-1">
			<Input
				bind:ref={input}
				bind:value
				{id}
				type="url"
				autocomplete="off"
				autocapitalize="off"
				spellcheck="false"
				enterkeyhint="send"
				required
				{placeholder}
				{disabled}
				readonly={saving}
				class="disabled:opacity-50"
				aria-invalid={problem !== undefined}
				aria-describedby={describedby ?? (problem === undefined ? undefined : `${id}-error`)}
				oninput={() => (problem = undefined)}
			/>
		</div>
		<Button
			type="submit"
			class="min-h-11 flex-auto px-4 text-base sm:flex-none"
			disabled={saving || disabled}
		>
			{problem === '' ? m.retry() : submit}
		</Button>
	</div>
	<div aria-live="polite">
		{#if disabled}
			{@render status?.()}
		{:else if saving}
			<p class="text-muted-foreground text-sm">{m.url_saving()}</p>
		{:else if problem !== undefined}
			<p id="{id}-error" class="text-destructive text-sm">{saveProblem(problem)}</p>
		{/if}
	</div>
	{@render children?.()}
</form>
