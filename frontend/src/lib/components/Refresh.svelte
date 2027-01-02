<!--
	Pull down to refresh, and a button that does the same (WCAG 2.5.1), in the app added to the
	iPhone's home screen. That one has no reload of its own; a browser does, so nothing is added there.
-->
<script lang="ts">
	import { onMount } from 'svelte';
	import RefreshIcon from '~icons/iconoir/refresh';
	import { Button } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';

	/** False when what is on screen could not be brought up to date. */
	let { onrefresh }: { onrefresh: () => Promise<boolean> } = $props();

	/** How far the finger has to move down, in CSS pixels. */
	const PULL = 80;

	let installed = $state(false);
	let pulled = $state(0);
	let busy = $state(false);
	let failed = $state(false);
	let start: { x: number; y: number } | undefined;

	async function refresh() {
		if (busy) return;
		busy = true;
		failed = false;
		failed = !(await onrefresh());
		busy = false;
	}

	function cancel() {
		start = undefined;
		pulled = 0;
	}

	function touchstart(event: TouchEvent) {
		cancel();
		// Only a single finger, on the page itself, that is scrolled to its top.
		const target = event.target as Element;
		if (event.touches.length !== 1 || window.scrollY > 0 || busy) return;
		if (target.closest?.('input, textarea, select, [role="dialog"], [role="alertdialog"]')) return;
		const { clientX: x, clientY: y } = event.touches[0];
		start = { x, y };
	}

	function touchmove(event: TouchEvent) {
		if (!start) return;
		const { clientX: x, clientY: y } = event.touches[0];
		const down = y - start.y;
		// Sideways, or with a second finger, is something else.
		if (event.touches.length !== 1 || Math.abs(x - start.x) > Math.max(down, 10)) return cancel();
		pulled = Math.max(0, down);
	}

	function touchend() {
		const far = pulled >= PULL;
		cancel();
		if (far) void refresh();
	}

	onMount(() => {
		// Only iOS has this property, and it is true in the home screen app.
		installed = (navigator as Navigator & { standalone?: boolean }).standalone === true;
		if (!installed) return;
		const passive = { passive: true };
		window.addEventListener('touchstart', touchstart, passive);
		window.addEventListener('touchmove', touchmove, passive);
		window.addEventListener('touchend', touchend, passive);
		window.addEventListener('touchcancel', cancel, passive);
		return () => {
			window.removeEventListener('touchstart', touchstart);
			window.removeEventListener('touchmove', touchmove);
			window.removeEventListener('touchend', touchend);
			window.removeEventListener('touchcancel', cancel);
		};
	});
</script>

{#if installed}
	<Button
		variant="ghost"
		size="icon-lg"
		class="min-h-11 min-w-11"
		aria-label={m.refresh()}
		title={m.refresh()}
		aria-disabled={busy}
		onclick={refresh}
	>
		<RefreshIcon class={['size-5', busy && 'motion-safe:animate-spin']} aria-hidden="true" />
	</Button>
	<!-- Over the page, so that nothing moves under the finger. -->
	<div
		class="pointer-events-none fixed inset-x-0 top-[max(0.5rem,env(safe-area-inset-top,0px))] z-30 flex justify-center px-4"
	>
		<p
			role="status"
			class={['text-sm', (pulled > 10 || busy || failed) && 'bg-muted rounded-full px-3 py-1']}
		>
			{#if busy}
				{m.refreshing()}
			{:else if failed}
				<span class="text-destructive">{m.refresh_failed()}</span>
			{:else if pulled >= PULL}
				{m.refresh_release()}
			{:else if pulled > 10}
				{m.refresh_pull()}
			{/if}
		</p>
	</div>
{/if}
