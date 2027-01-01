<!-- The save-only key of the iPhone Shortcut: issue, revoke and how to use it. -->
<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import ShortcutSteps from '#lib/components/ShortcutSteps.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import {
		dayText,
		getSaveKey,
		newSaveKey,
		revokeSaveKey,
		type SaveKeyState
	} from '#lib/saveKey.js';

	let loaded = $state<SaveKeyState>();
	let loadFailed = $state(false);
	// Held only while this screen is shown: the server keeps a hash.
	let secret = $state('');
	let endpoint = $state('');
	let busy = $state(false);
	let failed = $state(false);
	let guideOpen = $state(false);
	let confirming = $state<'replace' | 'revoke'>();
	// Of the dialog while it closes.
	let asked = $state<'replace' | 'revoke'>('revoke');
	let notice = $state('');
	let heading = $state<HTMLHeadingElement>();
	let createButton = $state<HTMLButtonElement | null>(null);
	let revokeButton = $state<HTMLButtonElement | null>(null);
	let copyKeyButton = $state<HTMLButtonElement | null>(null);

	const key = $derived(loaded?.key);
	const shortcut = $derived(loaded?.shortcut_url);
	const status = $derived.by(() => {
		if (!key) return m.shortcut_key_none();
		const day = (seconds: number) => dayText(seconds, Date.now(), getLocale());
		const created = day(key.created_at);
		return key.last_used_at === null
			? m.shortcut_key_unused({ created })
			: m.shortcut_key_used({ created, used: day(key.last_used_at) });
	});

	function signedOut(error: string) {
		if (error !== 'unauthorized') return false;
		void goto(resolve('/login'));
		return true;
	}

	async function load() {
		const result = await getSaveKey(fetch);
		if (!result.ok) {
			if (!signedOut(result.error) && !loaded) loadFailed = true;
			return;
		}
		loadFailed = false;
		loaded = result.data;
	}

	onMount(() => {
		endpoint = new URL('/api/shortcut', location.origin).href;
		void load();
	});

	function ask(action: 'replace' | 'revoke') {
		asked = action;
		confirming = action;
	}

	async function create() {
		confirming = undefined;
		if (busy || !loaded) return;
		busy = true;
		failed = false;
		notice = '';
		const result = await newSaveKey(fetch);
		if (!result.ok) {
			if (signedOut(result.error)) return;
			// The answer may have been lost after the key was made.
			await load();
			busy = false;
			failed = true;
			return;
		}
		busy = false;
		secret = result.data.secret;
		loaded = { ...loaded, key: { created_at: result.data.created_at, last_used_at: null } };
		await tick();
		copyKeyButton?.focus();
	}

	async function revoke() {
		confirming = undefined;
		if (busy || !loaded) return;
		busy = true;
		failed = false;
		notice = '';
		const result = await revokeSaveKey(fetch);
		busy = false;
		if (!result.ok) {
			if (signedOut(result.error)) return;
			failed = true;
			return;
		}
		secret = '';
		loaded = { ...loaded, key: null };
		notice = m.shortcut_revoked();
		await tick();
		createButton?.focus();
	}

	async function copy(text: string) {
		// Emptied first, so that the same message is announced again.
		notice = '';
		try {
			await navigator.clipboard.writeText(text);
			notice = m.shortcut_copied();
		} catch {
			notice = m.shortcut_copy_failed();
		}
	}
</script>

<section aria-labelledby="shortcut-heading" class="mt-8">
	<h2 id="shortcut-heading" bind:this={heading} tabindex="-1" class="font-heading font-bold">
		{m.shortcut_title()}
	</h2>
	<p class="text-muted-foreground mt-1 text-sm">{m.shortcut_intro()}</p>

	{#if loadFailed}
		<p class="mt-2" role="alert">{m.error_failed()}</p>
		<Button
			class="mt-3 min-h-11"
			onclick={() => {
				loadFailed = false;
				heading?.focus();
				void load();
			}}
		>
			{m.retry()}
		</Button>
	{:else if !loaded}
		<div class="mt-2 flex flex-col gap-2" aria-busy="true">
			<span class="sr-only">{m.loading()}</span>
			<Skeleton class="h-4 w-3/5" />
			<Skeleton class="h-11 w-full" />
		</div>
	{:else}
		<p class="mt-2 text-sm">{status}</p>
		{#if shortcut}
			<p class="mt-2 text-sm">{m.shortcut_ready()}</p>
		{/if}

		{#if secret}
			<div class="bg-muted mt-3 rounded-lg p-3">
				<p class="text-sm">{m.shortcut_secret_once()}</p>
				<p class="text-muted-foreground mt-2 text-xs">{m.shortcut_secret_label()}</p>
				<code class="block text-sm break-all select-all">{secret}</code>
				<Button
					bind:ref={copyKeyButton}
					class="mt-2 min-h-11 max-w-full whitespace-normal"
					onclick={() => copy(secret)}
				>
					{m.shortcut_copy_key()}
				</Button>
			</div>
		{/if}

		<div class="mt-3 flex flex-wrap gap-2">
			{#if !key}
				<Button
					bind:ref={createButton}
					class="min-h-11 max-w-full whitespace-normal"
					disabled={busy}
					onclick={create}
				>
					{m.shortcut_create()}
				</Button>
			{/if}
			{#if shortcut}
				<!-- A new tab: the key stays on this screen. -->
				<Button
					href={shortcut}
					target="_blank"
					rel="noreferrer"
					variant={key ? 'default' : 'outline'}
					class="min-h-11 max-w-full px-4 whitespace-normal"
				>
					{m.shortcut_add()}
				</Button>
			{/if}
			<Button
				variant={key && !shortcut ? 'default' : 'outline'}
				class="min-h-11 max-w-full px-4 whitespace-normal"
				aria-expanded={guideOpen}
				aria-controls="shortcut-guide"
				onclick={() => (guideOpen = !guideOpen)}
			>
				{shortcut ? m.shortcut_guide_manual() : m.shortcut_guide()}
			</Button>
			{#if key}
				<Button
					bind:ref={createButton}
					variant="outline"
					class="min-h-11 max-w-full whitespace-normal"
					disabled={busy}
					onclick={() => ask('replace')}
				>
					{m.shortcut_replace()}
				</Button>
				<Button
					bind:ref={revokeButton}
					variant="ghost"
					class="text-destructive min-h-11"
					disabled={busy}
					onclick={() => ask('revoke')}
				>
					{m.shortcut_revoke()}
				</Button>
			{/if}
		</div>
		<p class="text-muted-foreground text-sm" role="status">{notice}</p>
		<div aria-live="polite">
			{#if failed}
				<p class="text-destructive text-sm">{m.error_failed()}</p>
			{/if}
		</div>

		<div id="shortcut-guide" class="mt-2" hidden={!guideOpen}>
			<ShortcutSteps address={addressBox} />
		</div>
		{#if key}
			<p class="text-muted-foreground mt-2 text-sm">{m.shortcut_logout_note()}</p>
		{/if}
	{/if}
</section>

{#snippet addressBox()}
	<div class="bg-muted mt-2 rounded-lg p-3">
		<p class="text-muted-foreground text-xs">{m.shortcut_address_label()}</p>
		<code class="block text-sm break-all select-all">{endpoint}</code>
		<Button
			variant="outline"
			class="mt-2 min-h-11 max-w-full whitespace-normal"
			onclick={() => copy(endpoint)}
		>
			{m.shortcut_copy_address()}
		</Button>
	</div>
{/snippet}

<ConfirmDialog
	open={confirming !== undefined}
	title={asked === 'replace' ? m.shortcut_replace_title() : m.shortcut_revoke_title()}
	description={asked === 'replace' ? m.shortcut_replace_body() : m.shortcut_revoke_body()}
	action={asked === 'replace' ? m.shortcut_replace() : m.shortcut_revoke()}
	onconfirm={asked === 'replace' ? create : revoke}
	oncancel={() => (confirming = undefined)}
	onclosed={() => (asked === 'replace' ? createButton : (revokeButton ?? createButton))?.focus()}
/>
