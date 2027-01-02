<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { consent, track } from '#lib/analytics.svelte.js';
	import { deleteAccount, isPhrase, logOut, logOutAll } from '#lib/account.js';
	import { rememberSession } from '#lib/auth.js';
	import { goto, invalidateAll } from '$app/navigation';
	import { resolve } from '$app/paths';
	import AnalyticsSetting from '#lib/components/AnalyticsSetting.svelte';
	import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
	import { takeFocus } from '#lib/focus.js';
	import SaveKeySetting from '#lib/components/SaveKeySetting.svelte';
	import InviteSetting from '#lib/components/InviteSetting.svelte';
	import LanguageSelect from '#lib/components/LanguageSelect.svelte';
	import ReminderSetting from '#lib/components/ReminderSetting.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Skeleton } from '#lib/components/ui/skeleton/index.js';
	import type { Locale } from '#lib/i18n/locale.js';
	import { m } from '#lib/paraglide/messages.js';
	import { soon, wipe } from '#lib/reader/store.js';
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

	let leaving = $state(false);
	let logoutFailed = $state(false);
	let deleting = $state(false);
	let phrase = $state('');
	let deleteFailed = $state(false);
	let deleteButton = $state<HTMLButtonElement | null>(null);

	const phraseTyped = $derived(isPhrase(phrase, m.delete_phrase()));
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
		const form = event.currentTarget as HTMLElement;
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
			takeFocus(input, form);
			return;
		}
		saving = false;
		track('webhook_save');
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
			// The button could not take the focus while it was disabled.
			await tick();
			takeFocus(removeButton);
			return;
		}
		track('webhook_remove');
		webhook = { webhook_status: 'none', webhook_last4: null };
		replacing = false;
		address = '';
		saveError = undefined;
		notice = m.webhook_removed();
		await invalidateAll();
		await tick();
		input?.focus();
	}

	/**
	 * After logging out or deleting the account: nothing of it stays on this device, and the full
	 * load leaves nothing on the screen.
	 */
	async function toLogin() {
		// No answer to the next screen must not open the reader.
		rememberSession('out');
		// Not for ever: what is left over is removed at the next start.
		await soon(wipe, 3000);
		location.replace(resolve('/login'));
	}

	async function leave(call: typeof logOut, event: Event) {
		const opener = event.currentTarget as HTMLElement;
		if (leaving) return;
		leaving = true;
		logoutFailed = false;
		const result = await call(fetch);
		if (result.ok || result.error === 'unauthorized') return toLogin();
		leaving = false;
		logoutFailed = true;
		// The button lost the focus while it was disabled.
		await tick();
		takeFocus(opener, opener);
	}

	function closeDelete() {
		deleting = false;
		phrase = '';
		deleteFailed = false;
	}

	async function destroy() {
		if (leaving || !phraseTyped) return;
		leaving = true;
		deleteFailed = false;
		const result = await deleteAccount(fetch, phrase);
		// unauthorized: it is already gone, or the session ended and login says so.
		if (result.ok || result.error === 'unauthorized') return toLogin();
		leaving = false;
		deleteFailed = true;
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
				// This button is gone once pressed.
				heading?.focus();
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

<ReminderSetting {signedOut} />

<SaveKeySetting />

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

{#if consent.enabled}
	<!-- Not a named region: the consent banner has one of this name. -->
	<section class="mt-8">
		<h2 class="font-heading font-bold">{m.analytics_title()}</h2>
		<div class="mt-2">
			<AnalyticsSetting />
		</div>
		<p class="text-muted-foreground mt-2 text-sm">{m.privacy_analytics()}</p>
	</section>
{/if}

<InviteSetting />

<section aria-labelledby="account-heading" class="mt-8">
	<h2 id="account-heading" class="font-heading font-bold">{m.account_heading()}</h2>
	<div class="mt-2 flex flex-wrap gap-2">
		<Button
			variant="outline"
			class="min-h-11 max-w-full whitespace-normal"
			disabled={leaving}
			onclick={(event: MouseEvent) => leave(logOut, event)}
		>
			{m.logout()}
		</Button>
		<Button
			variant="outline"
			class="min-h-11 max-w-full whitespace-normal"
			disabled={leaving}
			onclick={(event: MouseEvent) => leave(logOutAll, event)}
		>
			{m.logout_all()}
		</Button>
	</div>
	<div aria-live="polite">
		{#if logoutFailed}
			<p class="text-destructive text-sm">{m.error_failed()}</p>
		{/if}
	</div>
	<Button
		bind:ref={deleteButton}
		variant="ghost"
		class="text-destructive mt-4 min-h-11"
		disabled={leaving}
		onclick={() => (deleting = true)}
	>
		{m.account_delete()}
	</Button>
</section>

<ConfirmDialog
	open={deleting}
	title={m.account_delete_title()}
	description={m.account_delete_body()}
	action={m.account_delete()}
	disabled={!phraseTyped || leaving}
	busy={leaving}
	onconfirm={destroy}
	oncancel={closeDelete}
	onclosed={() => deleteButton?.focus()}
>
	<p class="text-muted-foreground text-sm">{m.account_delete_remains()}</p>
	<form
		class="flex flex-col gap-1"
		novalidate
		onsubmit={(event) => {
			event.preventDefault();
			void destroy();
		}}
	>
		<label for="delete-phrase">{m.delete_phrase_label({ phrase: m.delete_phrase() })}</label>
		<Input
			bind:value={phrase}
			id="delete-phrase"
			type="text"
			autocomplete="off"
			autocapitalize="off"
			autocorrect="off"
			spellcheck="false"
			enterkeyhint="done"
			readonly={leaving}
		/>
		<div aria-live="polite">
			{#if deleteFailed}
				<p class="text-destructive text-sm">{m.error_failed()}</p>
			{/if}
		</div>
	</form>
</ConfirmDialog>

<ConfirmDialog
	open={confirming}
	title={m.webhook_remove_title()}
	description={m.webhook_remove_body()}
	action={m.webhook_remove()}
	onconfirm={remove}
	oncancel={() => (confirming = false)}
	onclosed={() => (removeButton?.isConnected ? removeButton : (input ?? heading))?.focus()}
/>
