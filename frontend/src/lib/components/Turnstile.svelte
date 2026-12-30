<script lang="ts">
	import { onMount } from 'svelte';
	import { loadTurnstile, type Turnstile } from '#lib/turnstile.js';

	type Props = {
		siteKey: string;
		language: string;
		/** The new token, or '' once there is none. */
		ontoken: (token: string) => void;
		onfail: (reason: 'load' | 'check') => void;
	};
	let { siteKey, language, ontoken, onfail }: Props = $props();

	let element: HTMLDivElement;
	let api: Turnstile | undefined;
	let id: string | undefined;
	let gone = false;
	let showing = false;

	async function show() {
		// A second press while the script loads must not render a second widget.
		if (showing) return;
		showing = true;
		try {
			api = await loadTurnstile();
		} catch {
			showing = false;
			if (!gone) onfail('load');
			return;
		}
		if (gone) return;
		id = api.render(element, {
			sitekey: siteKey,
			theme: 'auto',
			language,
			// The flexible widget is at least 300px wide; large text leaves less than that.
			size: element.clientWidth < 300 ? 'compact' : 'flexible',
			callback: ontoken,
			'expired-callback': () => ontoken(''),
			'error-callback': () => {
				ontoken('');
				onfail('check');
				return true;
			}
		});
		showing = false;
	}

	/** A token works once, so a new one is needed after each request. */
	export function reset() {
		ontoken('');
		if (api && id !== undefined) api.reset(id);
		else void show();
	}

	onMount(() => {
		void show();
		return () => {
			gone = true;
			if (api && id !== undefined) api.remove(id);
		};
	});
</script>

<div bind:this={element} class="w-full"></div>
