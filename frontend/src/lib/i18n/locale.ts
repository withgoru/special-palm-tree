import { building } from '$app/env';
import { defineCustomClientStrategy } from '#lib/paraglide/runtime.js';

export type Locale = 'ko' | 'en';

// Only a choice made with the language buttons is stored here.
const PICKED = 'locale';

let account: Locale | undefined;

export function isLocale(value: unknown) {
	return value === 'ko' || value === 'en';
}

/** Korean if the browser's first language is Korean, English otherwise. */
export function browserLocale(languages: readonly string[]) {
	return /^ko\b/i.test(languages[0] ?? '') ? 'ko' : 'en';
}

/** What was picked in this browser, or undefined. */
export function pickedLocale() {
	try {
		const value = localStorage.getItem(PICKED);
		return isLocale(value) ? (value as Locale) : undefined;
	} catch {
		return undefined;
	}
}

export function pickLocale(locale: Locale) {
	try {
		localStorage.setItem(PICKED, locale);
	} catch {
		// Storage is blocked: the choice cannot be kept.
	}
}

/** users.locale of the signed-in account. */
export function setAccountLocale(locale: Locale | undefined) {
	account = locale;
}

// Order (design.md): picked in this browser, then the account, then the browser language.
// Paraglide's own localStorage strategy is not used: it stores the browser language too.
defineCustomClientStrategy('custom-preferred', {
	// The prerendered page is in Korean, whatever the language of the build machine.
	getLocale: () =>
		building ? 'ko' : (pickedLocale() ?? account ?? browserLocale(navigator.languages)),
	// Paraglide calls this with whatever it resolved first, which is not a choice.
	setLocale: () => {}
});
