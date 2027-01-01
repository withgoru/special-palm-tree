<!-- The memo and the reminder date of a link, edited below its row (user-flow.md section 6). -->
<script lang="ts">
	import { onMount } from 'svelte';
	import { resolve } from '$app/paths';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import type { Item } from '#lib/items.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { browserZone, clockText, MAX_MEMO, momentIn, type Remind } from '#lib/reminder.js';

	let {
		item,
		remind,
		now,
		onsave,
		oncancel
	}: {
		item: Item;
		remind: Remind;
		now: number;
		/** Returns the error code, if it was not stored. */
		onsave: (memo: string, remindOn: string | null) => Promise<string | undefined>;
		oncancel: () => void;
	} = $props();

	// What is typed, not what arrives meanwhile.
	// svelte-ignore state_referenced_locally
	let memo = $state(item.memo);
	// svelte-ignore state_referenced_locally
	let date = $state(item.remind_on ?? '');
	let saving = $state(false);
	let problem = $state<string>();
	let memoInput = $state<HTMLInputElement | null>(null);
	let dateInput = $state<HTMLInputElement | null>(null);

	const zone = $derived(remind.time_zone ?? browserZone());
	const moment = $derived(momentIn(zone, now));
	const hint = $derived(
		date === moment.date && moment.time >= remind.time && date !== item.remind_on
			? m.remind_soon()
			: m.remind_hint({ time: clockText(remind.time, getLocale()) })
	);

	onMount(() => memoInput?.focus());

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (saving) return;
		problem = undefined;
		// A date typed in part has no value: saving it would clear the stored one.
		if (dateInput?.validity.badInput) problem = m.remind_bad_date();
		else if (date && date !== item.remind_on && date < moment.date) problem = m.remind_past();
		if (problem !== undefined) {
			dateInput?.focus();
			return;
		}
		saving = true;
		const error = await onsave(memo, date || null);
		saving = false;
		if (error === undefined) return;
		problem = error === 'past_date' ? m.remind_past() : m.error_failed();
	}

	function clear() {
		date = '';
		// An entry typed in part leaves the value empty already.
		if (dateInput) dateInput.value = '';
		problem = undefined;
		dateInput?.focus();
	}

	function keydown(event: KeyboardEvent) {
		// Escape also ends the composing of a character.
		if (event.key === 'Escape' && !event.isComposing && !saving) oncancel();
	}
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<form
	class="border-input flex basis-full flex-col gap-1 rounded-lg border p-3"
	aria-label={m.link_edit_of({ title: item.title })}
	novalidate
	onsubmit={save}
	onkeydown={keydown}
>
	<label for="memo-{item.id}">{m.link_memo_label()}</label>
	<Input
		bind:ref={memoInput}
		bind:value={memo}
		id="memo-{item.id}"
		type="text"
		maxlength={MAX_MEMO}
		enterkeyhint="done"
		readonly={saving}
	/>
	<label for="remind-{item.id}" class="mt-2">{m.remind_date_label()}</label>
	<Input
		bind:ref={dateInput}
		bind:value={date}
		id="remind-{item.id}"
		type="date"
		min={moment.date}
		readonly={saving}
		aria-invalid={problem !== undefined}
		aria-describedby="remind-hint-{item.id}"
		oninput={() => (problem = undefined)}
	/>
	<div id="remind-hint-{item.id}" class="text-muted-foreground text-sm">
		<p>{hint}</p>
		{#if date && !remind.connected}
			<p class="text-warning">{m.remind_unconnected()}</p>
			<a
				href={resolve('/settings')}
				class="text-primary flex min-h-11 w-fit items-center underline"
			>
				{m.remind_connect()}
			</a>
		{/if}
	</div>
	<div aria-live="polite">
		{#if problem !== undefined}
			<p class="text-destructive text-sm">{problem}</p>
		{/if}
	</div>
	<div class="mt-1 flex flex-wrap gap-2">
		<Button type="submit" class="min-h-11 px-4" aria-disabled={saving}>{m.save()}</Button>
		<Button variant="outline" class="min-h-11" disabled={saving} onclick={oncancel}>
			{m.cancel()}
		</Button>
		{#if date}
			<Button variant="ghost" class="min-h-11" disabled={saving} onclick={clear}>
				{m.remind_date_clear()}
			</Button>
		{/if}
	</div>
</form>
