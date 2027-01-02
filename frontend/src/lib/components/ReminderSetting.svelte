<!-- When reminders of links go out: a time of day and the zone it is in. -->
<script lang="ts">
	import { onMount } from 'svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { m } from '#lib/paraglide/messages.js';
	import { browserZone, getReminderTime, saveReminderTime } from '#lib/reminder.js';

	let { signedOut }: { signedOut: (error: string) => boolean } = $props();

	let loaded = $state(false);
	let loadFailed = $state(false);
	let time = $state('');
	let zone = $state('');
	let zones = $state<string[]>([]);
	let saving = $state(false);
	let failed = $state(false);
	let notice = $state('');
	let heading = $state<HTMLHeadingElement>();

	async function load() {
		loadFailed = false;
		const result = await getReminderTime(fetch);
		if (!result.ok) {
			if (!signedOut(result.error)) loadFailed = true;
			return;
		}
		time = result.data.remind_time;
		zone = result.data.time_zone ?? browserZone();
		// The list names neither UTC nor, in some browsers, the zone they report themselves.
		zones = [...new Set([zone, browserZone(), 'UTC', ...Intl.supportedValuesOf('timeZone')])];
		zones.sort();
		loaded = true;
	}

	onMount(() => void load());

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (saving || !time) return;
		saving = true;
		failed = false;
		notice = '';
		const result = await saveReminderTime(fetch, time, zone);
		saving = false;
		if (result.ok) notice = m.remind_saved();
		else if (!signedOut(result.error)) failed = true;
	}
</script>

<section aria-labelledby="reminder-heading" class="mt-8">
	<h2 id="reminder-heading" bind:this={heading} tabindex="-1" class="font-heading font-bold">
		{m.remind_settings_title()}
	</h2>
	<p class="text-muted-foreground text-sm">{m.remind_settings_help()}</p>
	{#if loadFailed}
		<p class="mt-2" role="alert">{m.error_failed()}</p>
		<Button
			class="mt-3 min-h-11"
			onclick={() => {
				heading?.focus();
				void load();
			}}
		>
			{m.retry()}
		</Button>
	{:else if !loaded}
		<div class="mt-2" aria-busy="true">
			<span class="sr-only">{m.loading()}</span>
			<Skeleton class="h-11 w-full" />
		</div>
	{:else}
		<form class="mt-2 flex flex-col gap-1" onsubmit={save}>
			<label for="remind-time">{m.remind_time_label()}</label>
			<Input
				bind:value={time}
				id="remind-time"
				type="time"
				class="w-40 max-w-full"
				required
				oninput={() => (notice = '')}
			/>
			<label for="remind-zone" class="mt-2">{m.remind_zone_label()}</label>
			<select
				bind:value={zone}
				id="remind-zone"
				class="border-input bg-background focus-visible:border-ring focus-visible:ring-ring min-h-11 w-full min-w-0 rounded-lg border px-3 text-base outline-hidden focus-visible:ring-3"
				onchange={() => (notice = '')}
			>
				{#each zones as name (name)}
					<option value={name}>{name}</option>
				{/each}
			</select>
			<div class="mt-1">
				<Button type="submit" class="min-h-11 px-4" aria-disabled={saving}>{m.save()}</Button>
			</div>
			<p class="text-muted-foreground text-sm" role="status">{notice}</p>
			<div aria-live="polite">
				{#if failed}
					<p class="text-destructive text-sm">{m.error_failed()}</p>
				{/if}
			</div>
		</form>
	{/if}
</section>
