<!-- shadcn-svelte's Alert Dialog (bits-ui), in the one shape the screens need. -->
<script lang="ts">
	import { AlertDialog } from 'bits-ui';
	import type { Snippet } from 'svelte';
	import { buttonVariants } from '#lib/components/ui/button/index.js';
	import { m } from '#lib/paraglide/messages.js';

	let {
		open,
		title,
		description,
		action,
		variant = 'destructive',
		disabled = false,
		busy = false,
		children,
		onconfirm,
		oncancel,
		onclosed
	}: {
		open: boolean;
		title: string;
		description: string;
		action: string;
		/** default: for an action that removes nothing. */
		variant?: 'default' | 'destructive';
		/** The action cannot be taken yet. */
		disabled?: boolean;
		/** The action is running: it cannot be cancelled, so the dialog stays. */
		busy?: boolean;
		/** Shown under the description. */
		children?: Snippet;
		onconfirm: () => void;
		oncancel: () => void;
		/** Where the focus goes once the dialog has closed. */
		onclosed: () => void;
	} = $props();
</script>

<AlertDialog.Root {open} onOpenChange={(value) => !value && oncancel()}>
	<AlertDialog.Portal>
		<AlertDialog.Overlay class="fixed inset-0 z-30 bg-black/50" />
		<AlertDialog.Content
			class="bg-popover text-popover-foreground fixed top-1/2 left-1/2 z-40 flex max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 flex-col gap-3 overflow-y-auto rounded-lg p-5 shadow-lg"
			onEscapeKeydown={(event) => busy && event.preventDefault()}
			onCloseAutoFocus={(event) => {
				event.preventDefault();
				onclosed();
			}}
		>
			<AlertDialog.Title class="font-heading font-bold [overflow-wrap:anywhere]">
				{title}
			</AlertDialog.Title>
			<AlertDialog.Description class="text-muted-foreground">
				{description}
			</AlertDialog.Description>
			{@render children?.()}
			<div class="flex flex-wrap justify-end gap-2">
				<AlertDialog.Cancel
					class={buttonVariants({ variant: 'outline', class: 'min-h-11' })}
					disabled={busy}
				>
					{m.cancel()}
				</AlertDialog.Cancel>
				<AlertDialog.Action
					class={buttonVariants({ variant, class: 'min-h-11' })}
					{disabled}
					onclick={onconfirm}
				>
					{action}
				</AlertDialog.Action>
			</div>
		</AlertDialog.Content>
	</AlertDialog.Portal>
</AlertDialog.Root>
