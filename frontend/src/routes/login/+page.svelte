<script lang="ts">
	import { tick } from 'svelte';
	import { resolve } from '$app/paths';
	import { consent, track } from '#lib/analytics.svelte.js';
	import {
		isEmail,
		requestCode,
		RESEND_SECONDS,
		secondsLeft,
		toCode,
		verifyCode
	} from '#lib/auth.js';
	import AnalyticsSetting from '#lib/components/AnalyticsSetting.svelte';
	import LanguageSelect from '#lib/components/LanguageSelect.svelte';
	import PrivacyNotice from '#lib/components/PrivacyNotice.svelte';
	import Turnstile from '#lib/components/Turnstile.svelte';
	import { takeFocus } from '#lib/focus.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { pickedLocale } from '#lib/i18n/locale.js';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { forgetAccount, soon } from '#lib/reader/store.js';

	// Public, and set when the frontend is built (docs/operations.md).
	const siteKey: string = import.meta.env.VITE_TURNSTILE_SITE_KEY ?? '';

	type Problem = 'human' | 'load' | 'failed' | 'code' | undefined;

	const problems = {
		human: m.error_human,
		load: m.error_human_load,
		failed: m.error_failed,
		code: m.error_code
	};

	let step = $state<'email' | 'code' | 'closed'>('email');
	let email = $state('');
	let code = $state('');
	let token = $state('');
	let busy = $state(false);
	let badEmail = $state(false);
	let problem = $state<Problem>(siteKey ? undefined : 'failed');
	let resendAt = $state(0);
	let now = $state(0);
	let emailInput = $state<HTMLInputElement | null>(null);
	let codeInput = $state<HTMLInputElement | null>(null);
	let turnstile = $state<Turnstile>();
	let closedHeading = $state<HTMLHeadingElement>();

	const wait = $derived(secondsLeft(resendAt, now));

	$effect(() => {
		if (step !== 'code') return;
		const timer = setInterval(() => (now = Date.now()), 500);
		return () => clearInterval(timer);
	});

	function newToken(value: string) {
		token = value;
		if (value && (problem === 'human' || problem === 'load')) problem = undefined;
	}

	/** To the message and not to a field, whose keyboard would cover it on a phone. */
	async function showProblem(form: HTMLElement) {
		await tick();
		takeFocus(document.getElementById('form-error'), form);
	}

	async function askForCode(event: SubmitEvent) {
		event.preventDefault();
		const form = event.currentTarget as HTMLElement;
		if (busy || !siteKey) return;
		const address = email.trim();
		badEmail = !isEmail(address);
		if (badEmail) {
			emailInput?.focus();
			return;
		}
		if (!token) {
			// Without the script there is no token to wait for: load it again.
			if (problem === 'load') turnstile?.reset();
			else problem = 'human';
			return;
		}
		busy = true;
		problem = undefined;
		const result = await requestCode(fetch, {
			email: address,
			turnstile_token: token,
			locale: getLocale()
		});
		busy = false;
		if (result === 'sent') {
			token = '';
			code = '';
			now = Date.now();
			resendAt = now + RESEND_SECONDS * 1000;
			step = 'code';
			await tick();
			codeInput?.focus();
			return;
		}
		turnstile?.reset();
		if (result === 'email') {
			badEmail = true;
			emailInput?.focus();
		} else {
			problem = result;
			// The pressed button lost the focus while it was disabled.
			await showProblem(form);
		}
	}

	async function checkCode(event: SubmitEvent) {
		event.preventDefault();
		const form = event.currentTarget as HTMLElement;
		if (busy) return;
		if (code.length !== 6) {
			problem = 'code';
			codeInput?.focus();
			return;
		}
		busy = true;
		problem = undefined;
		const result = await verifyCode(fetch, {
			email: email.trim(),
			code,
			locale: pickedLocale(),
			shown_locale: getLocale()
		});
		if (result === 'signed_in') {
			track('login');
			// Who signed in is known only from the next answer: show nobody's articles until then.
			await soon(forgetAccount);
			// A full load, so that nothing from before sign-in stays. busy stays on until then.
			location.replace(resolve('/posts'));
			return;
		}
		busy = false;
		if (result === 'closed') {
			step = 'closed';
			await tick();
			closedHeading?.focus();
		} else {
			problem = result;
			if (result === 'code') codeInput?.focus();
			else await showProblem(form);
		}
	}

	async function startAgain() {
		step = 'email';
		problem = undefined;
		await tick();
		emailInput?.focus();
	}
</script>

<svelte:head>
	<title>{step === 'closed' ? m.closed_title() : m.login_title()} · special-palm-tree</title>
</svelte:head>

{#snippet failure()}
	<!-- Always present, so that screen readers announce what appears in it. -->
	<div aria-live="polite">
		{#if problem}
			<p id="form-error" tabindex="-1" class="text-destructive">{problems[problem]()}</p>
			{#if problem === 'failed' && siteKey}
				<Button type="submit" variant="outline" class="mt-2" disabled={busy}>{m.retry()}</Button>
			{/if}
		{/if}
	</div>
{/snippet}

<div class="mx-auto flex w-full max-w-sm flex-col gap-6">
	{#if step === 'closed'}
		<h1 bind:this={closedHeading} tabindex="-1">{m.closed_title()}</h1>
		<p role="status">{m.closed_body()}</p>
	{:else}
		<header class="flex flex-col gap-1">
			<h1>{m.login_title()}</h1>
			<p class="text-muted-foreground">{m.login_intro()}</p>
		</header>

		{#if step === 'email'}
			<form class="flex flex-col gap-4" novalidate onsubmit={askForCode}>
				<div class="flex flex-col gap-1">
					<label for="email">{m.email_label()}</label>
					<Input
						bind:ref={emailInput}
						bind:value={email}
						id="email"
						name="email"
						type="email"
						autocomplete="email"
						spellcheck="false"
						enterkeyhint="send"
						required
						aria-invalid={badEmail}
						aria-describedby={badEmail ? 'email-error' : undefined}
						oninput={() => (badEmail = false)}
					/>
					<div aria-live="polite">
						{#if badEmail}
							<p id="email-error" class="text-destructive text-sm">{m.error_email()}</p>
						{/if}
					</div>
				</div>
				{#if siteKey}
					<Turnstile
						bind:this={turnstile}
						{siteKey}
						language={getLocale()}
						ontoken={newToken}
						onfail={(reason) => (problem = reason === 'load' ? 'load' : 'human')}
					/>
				{/if}
				{@render failure()}
				<Button type="submit" class="min-h-11 w-full text-base" disabled={busy || !siteKey}>
					{m.get_code()}
				</Button>
				<p class="text-muted-foreground text-sm">{m.invite_note()}</p>
			</form>
		{:else}
			<form class="flex flex-col gap-4" novalidate onsubmit={checkCode}>
				<p id="code-sent" role="status">{m.code_sent()}</p>
				<div class="flex flex-col gap-1">
					<label for="code">{m.code_label()}</label>
					<Input
						bind:ref={codeInput}
						bind:value={code}
						id="code"
						name="code"
						type="text"
						inputmode="numeric"
						autocomplete="one-time-code"
						spellcheck="false"
						enterkeyhint="done"
						required
						class="tracking-[0.35em]"
						aria-invalid={problem === 'code'}
						aria-describedby={problem === 'code'
							? 'form-error code-sent code-help'
							: 'code-sent code-help'}
						oninput={() => {
							code = toCode(code);
							if (problem === 'code') problem = undefined;
						}}
					/>
				</div>
				{@render failure()}
				<Button type="submit" class="min-h-11 w-full text-base" disabled={busy}>
					{m.confirm_code()}
				</Button>
				<Button variant="outline" class="min-h-11 w-full" disabled={wait > 0} onclick={startAgain}>
					{wait > 0 ? m.resend_wait({ seconds: wait }) : m.resend()}
				</Button>
				<p id="code-help" class="text-muted-foreground text-sm">{m.code_help()}</p>
			</form>
		{/if}

		<a href={resolve('/')} class="text-primary flex min-h-11 items-center self-start underline">
			{m.landing_link()}
		</a>
		<PrivacyNotice />
		<!-- Turning it off reloads the page, which would drop the code step. -->
		{#if consent.enabled && step === 'email'}
			<AnalyticsSetting />
		{/if}
	{/if}
	{#if step !== 'code'}
		<!-- Changing the language reloads the page, which would drop the code step. -->
		<LanguageSelect />
	{/if}
</div>
