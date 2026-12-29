import { defineCustomClientStrategy } from '#lib/paraglide/runtime.js';

/** Korean if the browser's first language is Korean, English otherwise. */
export function browserLocale(languages: readonly string[]) {
	return /^ko\b/i.test(languages[0] ?? '') ? 'ko' : 'en';
}

// Order: value chosen in this browser (localStorage), then the browser language.
// The account locale (users.locale) goes between the two once sign-in exists.
defineCustomClientStrategy('custom-browserLanguage', {
	getLocale: () => browserLocale(navigator.languages),
	setLocale: () => {}
});
