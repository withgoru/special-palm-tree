<!-- In place of SvelteKit's own error page, which is English in both languages. -->
<script lang="ts">
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { m } from '#lib/paraglide/messages.js';

	const title = $derived(page.status === 404 ? m.not_found_title() : m.error_failed());
</script>

<svelte:head>
	<title>{title} · special-palm-tree</title>
</svelte:head>

<h1>{title}</h1>
<a href={resolve('/')} class="text-primary mt-2 flex min-h-11 w-fit items-center underline">
	{m.home_link()}
</a>
