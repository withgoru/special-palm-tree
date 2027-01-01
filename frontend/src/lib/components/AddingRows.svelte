<!-- The addresses being stored, and those that were not (lib/adding.svelte.ts). -->
<script lang="ts">
	import type { Adding } from '#lib/adding.svelte.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { saveProblem } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';

	let {
		rows,
		onretry,
		onedit,
		ondismiss
	}: {
		rows: Adding[];
		onretry: (row: Adding) => void;
		/** Puts the address back into its field. */
		onedit: (row: Adding) => void;
		ondismiss: (row: Adding) => void;
	} = $props();

	// The same address would fail the same way.
	const FINAL = ['blocked_url', 'invalid_request', 'already_saved', 'save_limit'];
	const button = 'text-primary min-h-11 min-w-11 px-1 hover:bg-transparent hover:underline';
</script>

{#if rows.length}
	<ul class="flex flex-col gap-2" aria-label={m.adding_list()}>
		{#each rows as row (row.key)}
			<li id="adding-{row.key}" tabindex="-1" class="min-w-0 py-1">
				<p class="truncate text-[0.9375rem]" title={row.url}><bdi>{row.url}</bdi></p>
				{#if row.error === undefined}
					<p class="text-muted-foreground text-sm">{m.adding_saving()}</p>
				{:else}
					<p class="text-destructive text-sm">{saveProblem(row.error)}</p>
					<div class="flex flex-wrap gap-x-3">
						{#if !FINAL.includes(row.error)}
							<Button
								variant="ghost"
								class={button}
								aria-label={m.adding_retry_of({ url: row.url })}
								onclick={() => onretry(row)}
							>
								{m.retry()}
							</Button>
						{/if}
						<Button
							variant="ghost"
							class={button}
							aria-label={m.adding_edit_of({ url: row.url })}
							onclick={() => onedit(row)}
						>
							{m.adding_edit()}
						</Button>
						<Button
							variant="ghost"
							class={button}
							aria-label={m.adding_dismiss_of({ url: row.url })}
							onclick={() => ondismiss(row)}
						>
							{m.adding_dismiss()}
						</Button>
					</div>
				{/if}
			</li>
		{/each}
	</ul>
{/if}
