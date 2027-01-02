<!-- Only where the page has an end: "Posts" and "Links" keep loading as they are scrolled. -->
<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';

	const REPO = 'https://github.com/withgoru/snagfeed';
	const endless = $derived(
		page.url.pathname === resolve('/posts') || page.url.pathname === resolve('/links')
	);
</script>

{#if !endless}
	<footer
		class="border-border text-muted-foreground mx-auto flex w-full max-w-[45rem] flex-wrap items-center gap-x-4 border-t py-2 pr-[max(1.25rem,env(safe-area-inset-right,0px))] pl-[max(1.25rem,env(safe-area-inset-left,0px))] text-sm"
	>
		<span class="mr-auto">Snagfeed</span>
		<a href={REPO} class="flex min-h-11 min-w-11 items-center underline">GitHub</a>
		<a href="{REPO}/blob/main/LICENSE" class="flex min-h-11 min-w-11 items-center underline">
			MIT License
		</a>
	</footer>
{/if}
