<!-- Changes the answer of the consent banner. -->
<script lang="ts">
	import { choose, consent } from '#lib/analytics.svelte.js';
	import { Switch } from '#lib/components/ui/switch/index.js';
	import { m } from '#lib/paraglide/messages.js';

	const id = $props.id();
</script>

<div class="flex items-center justify-between gap-3">
	<label for={id} class="min-w-0">{m.analytics_switch()}</label>
	<Switch
		{id}
		aria-describedby="{id}-hint"
		bind:checked={() => consent.choice === 'granted', (on) => choose(on ? 'granted' : 'denied')}
	/>
</div>
<p id="{id}-hint" class="text-muted-foreground text-sm">{m.analytics_hint()}</p>
