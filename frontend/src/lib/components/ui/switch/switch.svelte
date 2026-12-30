<script lang="ts">
	import { Switch as SwitchPrimitive } from 'bits-ui';
	import { cn } from '#lib/utils.js';

	let {
		ref = $bindable(null),
		class: className,
		checked = $bindable(false),
		...restProps
	}: Omit<SwitchPrimitive.RootProps, 'children' | 'child'> = $props();
</script>

<!-- The button is the 44px target; the track inside is what is seen. -->
<SwitchPrimitive.Root
	bind:ref
	bind:checked
	data-slot="switch"
	class={cn(
		'group/switch focus-visible:ring-ring inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-lg outline-hidden focus-visible:ring-3',
		className
	)}
	{...restProps}
>
	<span
		class="bg-input group-data-[state=checked]/switch:bg-primary inline-flex h-5 w-9 items-center rounded-full p-0.5 transition-colors forced-colors:border forced-colors:border-[ButtonText] forced-colors:group-data-[state=checked]/switch:bg-[Highlight]"
	>
		<SwitchPrimitive.Thumb
			class="bg-background block size-4 rounded-full transition-transform data-[state=checked]:translate-x-4 forced-colors:bg-[ButtonText] forced-colors:data-[state=checked]:bg-[HighlightText]"
		/>
	</span>
</SwitchPrimitive.Root>
