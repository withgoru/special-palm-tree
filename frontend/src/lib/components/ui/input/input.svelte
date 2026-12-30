<script lang="ts">
	import type { HTMLInputAttributes } from 'svelte/elements';
	import { cn, type WithElementRef } from '#lib/utils.js';

	let {
		ref = $bindable(null),
		value = $bindable(''),
		class: className,
		...restProps
	}: WithElementRef<HTMLInputAttributes, HTMLInputElement> = $props();
</script>

<input
	bind:this={ref}
	bind:value
	data-slot="input"
	class={cn(
		'border-input bg-background focus-visible:border-ring focus-visible:ring-ring aria-invalid:border-destructive min-h-11 w-full min-w-0 rounded-lg border px-3 text-base outline-hidden focus-visible:ring-3',
		className
	)}
	{...restProps}
/>
