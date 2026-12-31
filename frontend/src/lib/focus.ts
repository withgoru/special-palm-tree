/**
 * Moves the focus to target after a failure or a change that took its place, but not away from
 * where the user has moved it meanwhile. from: what counts as not moved, besides the body.
 */
export function takeFocus(target: HTMLElement | null | undefined, from?: Element | null) {
	const active = document.activeElement;
	if (!active || active === document.body || from?.contains(active)) target?.focus();
}
