<!-- Copies a text and says beside the button whether that worked. -->
<script lang="ts">
	import Check from '~icons/iconoir/check';
	import { Button, type ButtonVariant } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';

	let {
		ref = $bindable(null),
		text,
		label,
		variant = 'default'
	}: {
		ref?: HTMLButtonElement | null;
		text: string;
		label: string;
		variant?: ButtonVariant;
	} = $props();

	let result = $state<{ of: string; copied: boolean }>();
	// Of another text, a replaced key for one, nothing is said.
	const said = $derived(result?.of === text ? result : undefined);

	async function copy() {
		// Emptied first, so that the same message is announced again.
		result = undefined;
		const of = text;
		try {
			await navigator.clipboard.writeText(of);
			result = { of, copied: true };
		} catch {
			result = { of, copied: false };
		}
	}
</script>

<div class="mt-2 flex flex-wrap items-center gap-x-3">
	<Button bind:ref {variant} class="min-h-11 max-w-full whitespace-normal" onclick={copy}>
		{label}
	</Button>
	<p role="status" class="flex items-center gap-1 text-sm">
		{#if said?.copied}
			<Check aria-hidden="true" class="size-4 shrink-0" />
			{m.shortcut_copied()}
		{:else if said}
			<span class="text-destructive">{m.shortcut_copy_failed()}</span>
		{/if}
	</p>
</div>
