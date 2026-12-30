<script lang="ts">
	import { resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';
</script>

<svelte:head>
	<title>{m.nav_items()} · special-palm-tree</title>
</svelte:head>

<h1>{m.nav_items()}</h1>

<!-- There is no list yet, so every account is at its first start (user-flow.md section 3). -->
<p class="mt-4">{m.start_body()}</p>
<ol class="mt-4 flex flex-col items-start gap-3">
	<li>
		<Button href={resolve('/settings')} class="min-h-11">{m.start_discord()}</Button>
		<p class="text-muted-foreground mt-1 text-sm">{m.start_discord_why()}</p>
	</li>
	<li>
		<Button href={resolve('/feeds')} variant="outline" class="min-h-11">{m.start_feed()}</Button>
	</li>
</ol>
