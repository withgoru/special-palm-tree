<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { goto, invalidateAll } from '$app/navigation';
	import { resolve } from '$app/paths';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import LanguageSelect from '#lib/components/LanguageSelect.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import type { Locale } from '#lib/i18n/locale.js';
	import { m } from '#lib/paraglide/messages.js';
	import {
		getWebhook,
		removeWebhook,
		saveLocale,
		saveWebhook,
		type Webhook,
		webhookProblem
	} from '#lib/webhook.js';

	let webhook = $state<Webhook>();
	let loadFailed = $state(false);
	let replacing = $state(false);
	let address = $state('');
	let saving = $state(false);
	let removing = $state(false);
	let confirming = $state(false);
	let saveError = $state<string>();
	let removeFailed = $state(false);
	let localeFailed = $state(false);
	let notice = $state('');
	let input = $state<HTMLInputElement | null>(null);
	let replaceButton = $state<HTMLButtonElement | null>(null);
	let removeButton = $state<HTMLButtonElement | null>(null);
	let heading = $state<HTMLHeadingElement>();

	const connected = $derived(webhook?.webhook_status === 'ok');
	const formOpen = $derived(webhook !== undefined && (!connected || replacing));

	/** An expired session goes to the login screen, as on any change of page. */
	function signedOut(error: string) {
		if (error !== 'unauthorized') return false;
		void goto(resolve('/login'));
		return true;
	}

	async function load() {
		const result = await getWebhook(fetch);
		if (!result.ok) {
			if (!signedOut(result.error) && !webhook) loadFailed = true;
			return;
		}
		loadFailed = false;
		webhook = result.data;
	}

	onMount(() => void load());

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (saving || removing) return;
		notice = '';
		removeFailed = false;
		const url = address.trim();
		if (!url) {
			saveError = 'invalid_webhook_url';
			input?.focus();
			return;
		}
		saving = true;
		saveError = undefined;
		const result = await saveWebhook(fetch, url);
		if (!result.ok) {
			if (signedOut(result.error)) return;
			// The answer was lost, or it changed elsewhere: show what is saved now.
			if (result.error === '' || result.error === 'webhook_changed') await load();
			saving = false;
			saveError = result.error;
			await tick();
			input?.focus();
			return;
		}
		saving = false;
		webhook = result.data;
		address = '';
		replacing = false;
		notice = m.webhook_saved();
		// The banner of the layout follows the account.
		await invalidateAll();
		await tick();
		replaceButton?.focus();
	}

	async function replace() {
		replacing = true;
		notice = '';
		removeFailed = false;
		await tick();
		input?.focus();
	}

	async function cancel() {
		replacing = false;
		address = '';
		saveError = undefined;
		await tick();
		replaceButton?.focus();
	}

	async function remove() {
		confirming = false;
		if (saving || removing) return;
		removing = true;
		notice = '';
		removeFailed = false;
		const result = await removeWebhook(fetch);
		removing = false;
		if (!result.ok) {
			if (signedOut(result.error)) return;
			removeFailed = true;
			return;
		}
		webhook = { webhook_status: 'none', webhook_last4: null };
		replacing = false;
		address = '';
		saveError = undefined;
		notice = m.webhook_removed();
		await invalidateAll();
		await tick();
		input?.focus();
	}

	async function storeLocale(locale: Locale) {
		localeFailed = false;
		const result = await saveLocale(fetch, locale);
		if (!result.ok && !signedOut(result.error)) localeFailed = true;
		return result.ok;
	}
</script>

<svelte:head>
	<title>{m.nav_settings()} · special-palm-tree</title>
</svelte:head>

<h1>{m.nav_settings()}</h1>

<section aria-labelledby="discord-heading" class="mt-4">
	<h2 id="discord-heading" bind:this={heading} tabindex="-1" class="font-heading font-bold">
		Discord
	</h2>

	<p class="text-muted-foreground text-sm" role="status">{notice}</p>

	{#if loadFailed}
		<p class="mt-2" role="alert">{m.error_failed()}</p>
		<Button
			class="mt-3 min-h-11"
			onclick={() => {
				loadFailed = false;
				void load();
			}}
		>
			{m.retry()}
		</Button>
	{:else if !webhook}
		<div class="mt-2 flex flex-col gap-2" aria-busy="true">
			<span class="sr-only">{m.loading()}</span>
			<Skeleton class="h-4 w-3/5" />
			<Skeleton class="h-11 w-full" />
		</div>
	{:else}
		{#if connected}
			<p class="mt-1">
				{webhook.webhook_last4
					? m.webhook_connected({ last4: webhook.webhook_last4 })
					: m.webhook_connected_unknown()}
			</p>
		{:else if webhook.webhook_status === 'invalid'}
			<p class="text-warning mt-1">{m.webhook_broken_help()}</p>
		{:else if webhook.webhook_status === 'unreadable'}
			<p class="text-warning mt-1">{m.webhook_unreadable_help()}</p>
		{/if}

		{#if formOpen}
			<p class="mt-2 text-sm">{m.webhook_howto()}</p>
			<p class="text-muted-foreground text-sm">{m.webhook_howto_note()}</p>
			<form class="mt-3 flex flex-col gap-1" novalidate onsubmit={save}>
				<label for="webhook-url">{m.webhook_url_label()}</label>
				<Input
					bind:ref={input}
					bind:value={address}
					id="webhook-url"
					type="url"
					autocomplete="off"
					autocapitalize="off"
					spellcheck="false"
					enterkeyhint="send"
					required
					readonly={saving}
					aria-invalid={saveError !== undefined}
					aria-describedby={saveError === undefined ? undefined : 'webhook-url-error'}
					oninput={() => (saveError = undefined)}
				/>
				<div aria-live="polite">
					{#if saving}
						<p class="text-muted-foreground text-sm">{m.webhook_checking()}</p>
					{:else if saveError !== undefined}
						<p id="webhook-url-error" class="text-destructive text-sm">
							{webhookProblem(saveError)}
						</p>
					{/if}
				</div>
				<div class="mt-1 flex flex-wrap gap-2">
					<Button
						type="submit"
						class="min-h-11 max-w-full px-4 whitespace-normal"
						disabled={saving || removing}
					>
						{m.webhook_save()}
					</Button>
					{#if replacing && connected}
						<Button variant="outline" class="min-h-11" disabled={saving} onclick={cancel}>
							{m.cancel()}
						</Button>
					{/if}
				</div>
			</form>
		{/if}

		{#if webhook.webhook_status !== 'none'}
			<div class="mt-3 flex flex-wrap gap-2">
				{#if connected && !replacing}
					<Button
						bind:ref={replaceButton}
						variant="outline"
						class="min-h-11"
						disabled={removing}
						onclick={replace}
					>
						{m.webhook_replace()}
					</Button>
				{/if}
				<Button
					bind:ref={removeButton}
					variant="ghost"
					class="text-destructive min-h-11"
					disabled={saving || removing}
					onclick={() => (confirming = true)}
				>
					{m.webhook_remove()}
				</Button>
			</div>
			<div aria-live="polite">
				{#if removeFailed}
					<p class="text-destructive text-sm">{m.error_failed()}</p>
				{/if}
			</div>
		{/if}
	{/if}
</section>

<section aria-labelledby="language-heading" class="mt-8">
	<h2 id="language-heading" class="font-heading font-bold">{m.language_label()}</h2>
	<div class="mt-2">
		<LanguageSelect save={storeLocale} />
	</div>
	<div aria-live="polite">
		{#if localeFailed}
			<p class="text-destructive text-sm">{m.error_failed()}</p>
		{/if}
	</div>
</section>

<ConfirmDialog
	open={confirming}
	title={m.webhook_remove_title()}
	description={m.webhook_remove_body()}
	action={m.webhook_remove()}
	onconfirm={remove}
	oncancel={() => (confirming = false)}
	onclosed={() => (removeButton?.isConnected ? removeButton : (input ?? heading))?.focus()}
/>
