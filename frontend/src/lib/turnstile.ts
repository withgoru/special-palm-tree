/** Loads Cloudflare Turnstile, the one script from another origin (design-system.md section 1). */

export type TurnstileOptions = {
	sitekey: string;
	theme: 'auto';
	language: string;
	size: 'flexible' | 'compact';
	callback: (token: string) => void;
	'expired-callback': () => void;
	'error-callback': () => boolean;
};

export type Turnstile = {
	render: (element: HTMLElement, options: TurnstileOptions) => string;
	reset: (id: string) => void;
	remove: (id: string) => void;
};

declare global {
	interface Window {
		turnstile?: Turnstile;
	}
}

const SOURCE = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';

let loading: Promise<Turnstile> | undefined;

export function loadTurnstile() {
	loading ??= new Promise<Turnstile>((resolve, reject) => {
		const script = document.createElement('script');
		const fail = () => {
			script.remove();
			loading = undefined;
			reject(new Error('turnstile_load_failed'));
		};
		script.src = SOURCE;
		script.onload = () => (window.turnstile ? resolve(window.turnstile) : fail());
		script.onerror = fail;
		document.head.append(script);
	});
	return loading;
}
