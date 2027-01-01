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
	// About what is in the date field, apart from a failure to store.
	let dateProblem = $state<string>();
	let failed = $state(false);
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
		dateProblem = undefined;
		failed = false;
		// A date typed in part has no value: saving it would clear the stored one.
		if (dateInput?.validity.badInput) dateProblem = m.remind_bad_date();
		else if (date && date !== item.remind_on && date < moment.date) dateProblem = m.remind_past();
		if (dateProblem !== undefined) {
			dateInput?.focus();
			return;
		}
		saving = true;
		const error = await onsave(memo, date || null);
		saving = false;
		if (error === undefined) return;
		if (error === 'past_date') dateProblem = m.remind_past();
		else failed = true;
	}

	function clear() {
		date = '';
		// An entry typed in part leaves the value empty already.
		if (dateInput) dateInput.value = '';
		dateProblem = undefined;
		dateInput?.focus();
	}

	function keydown(event: KeyboardEvent) {
		// Escape also ends the composing of a character.
		if (event.key === 'Escape' && !event.isComposing && !saving) oncancel();
	}
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<form
	class="border-input flex min-w-0 basis-full flex-col gap-1 rounded-lg border p-3"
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
		aria-invalid={dateProblem !== undefined}
		aria-describedby="remind-hint-{item.id} remind-error-{item.id}"
		oninput={() => (dateProblem = undefined)}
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
		<div id="remind-error-{item.id}">
			{#if dateProblem !== undefined}
				<p class="text-destructive text-sm">{dateProblem}</p>
			{/if}
		</div>
		{#if failed}
			<p class="text-destructive text-sm">{m.error_failed()}</p>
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
