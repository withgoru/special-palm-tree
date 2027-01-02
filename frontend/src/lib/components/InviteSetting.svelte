<!-- The Owner's invite list. Nothing is shown to anyone else: the server answers 404. -->
<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import CopyButton from '#lib/components/CopyButton.svelte';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { takeFocus } from '#lib/focus.js';
	import { addInvite, getInvites, type InviteList, removeInvite } from '#lib/invites.js';
	import { m } from '#lib/paraglide/messages.js';

	let list = $state<InviteList>();
	let email = $state('');
	let busy = $state(false);
	let problem = $state('');
	let notice = $state('');
	let origin = $state('');
	let input = $state<HTMLInputElement | null>(null);

	onMount(async () => {
		origin = location.origin;
		const result = await getInvites(fetch);
		if (result.ok) list = result.data;
	});

	/** Says why a change did not happen. */
	function failed(error: string) {
		if (error === 'unauthorized') void goto(resolve('/login'));
		else problem = error === 'invalid_email' ? m.invite_invalid() : m.error_failed();
	}

	async function add(event: SubmitEvent) {
		event.preventDefault();
		const form = event.currentTarget as HTMLElement;
		if (busy) return;
		busy = true;
		problem = '';
		notice = '';
		const result = await addInvite(fetch, email);
		busy = false;
		if (result.ok) {
			list = result.data;
			notice = result.data.added ? m.invite_added() : m.invite_already();
			email = '';
		} else {
			failed(result.error);
		}
		await tick();
		takeFocus(input, form);
	}

	async function remove(address: string, event: Event) {
		const button = event.currentTarget as HTMLElement;
		if (busy) return;
		busy = true;
		problem = '';
		notice = '';
		const result = await removeInvite(fetch, address);
		busy = false;
		if (!result.ok) {
			failed(result.error);
			// The button lost the focus while it was disabled.
			await tick();
			takeFocus(button, button);
			return;
		}
		list = result.data;
		// Still listed: they signed up meanwhile, and the server keeps such an invite.
		if (list.invites.some((invite) => invite.email === address)) problem = m.invite_kept();
		else notice = m.invite_removed();
		// The button is gone, with its row or because they signed up.
		await tick();
		input?.focus();
	}
</script>

{#if list}
	<section aria-labelledby="invite-heading" class="mt-8">
		<h2 id="invite-heading" class="font-heading font-bold">{m.invite_title()}</h2>
		<p class="text-muted-foreground mt-1 text-sm">
			{m.invite_count({ count: list.accounts, max: list.max_accounts })}
		</p>
		{#if list.accounts >= list.max_accounts}
			<p class="text-warning mt-1 text-sm">{m.invite_full()}</p>
		{/if}

		<form class="mt-3 flex flex-col gap-1" novalidate onsubmit={add}>
			<label for="invite-email">{m.invite_email_label()}</label>
			<div class="flex flex-wrap gap-2">
				<Input
					bind:ref={input}
					bind:value={email}
					id="invite-email"
					class="min-w-0 flex-1 basis-48"
					type="email"
					autocomplete="off"
					autocapitalize="off"
					spellcheck="false"
					enterkeyhint="send"
					required
					readonly={busy}
					aria-invalid={problem === m.invite_invalid()}
					aria-describedby={problem === m.invite_invalid() ? 'invite-problem' : undefined}
					oninput={() => (problem = '')}
				/>
				<Button type="submit" class="min-h-11 max-w-full whitespace-normal" disabled={busy}>
					{m.invite_add()}
				</Button>
			</div>
		</form>
		<p class="text-muted-foreground mt-1 text-sm" role="status">{notice}</p>
		<div aria-live="polite">
			{#if problem}
				<p id="invite-problem" class="text-destructive text-sm">{problem}</p>
			{/if}
		</div>

		<p class="mt-2 text-sm">{m.invite_tell()}</p>
		<CopyButton text={origin} label={m.invite_copy_address()} variant="outline" />

		<ul class="divide-border mt-3 flex flex-col divide-y">
			{#each list.invites as invite (invite.email)}
				<li class="flex min-h-11 flex-wrap items-center justify-between gap-x-3 py-2">
					<span class="min-w-0 break-all">{invite.email}</span>
					<span class="ml-auto flex items-center gap-2 text-sm">
						<span class="text-muted-foreground">
							{invite.joined ? m.invite_joined() : m.invite_waiting()}
						</span>
						{#if !invite.joined}
							<Button
								variant="ghost"
								class="text-destructive min-h-11"
								aria-label={m.invite_remove_of({ email: invite.email })}
								disabled={busy}
								onclick={(event: MouseEvent) => remove(invite.email, event)}
							>
								{m.invite_remove()}
							</Button>
						{/if}
					</span>
				</li>
			{/each}
		</ul>
	</section>
{/if}
