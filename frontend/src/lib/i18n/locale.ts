import { defineCustomClientStrategy } from '#lib/paraglide/runtime.js';

/** Korean if the browser's first language is Korean, English otherwise. */
export function browserLocale(languages: readonly string[]) {
	return /^ko\b/i.test(languages[0] ?? '') ? 'ko' : 'en';
}

// Order: value chosen in this browser (localStorage), then the browser language. Paraglide
// stores the first result, and sign-in sends it to the account (users.locale, used for mail).
defineCustomClientStrategy('custom-browserLanguage', {
	getLocale: () => browserLocale(navigator.languages),
	setLocale: () => {}
});
