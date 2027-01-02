/**
 * Answers that come after the list on screen was read again: of the same account they apply to it,
 * of another account they are dropped.
 */
import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ReaderLinks from '#lib/components/ReaderLinks.svelte';
import type { Change } from '#lib/reader/store.js';
import Links from '../routes/links/+page.svelte';
import Posts from '../routes/posts/+page.svelte';

const FAILED = 'Please try again in a moment.';
const listeners = new Set<(change: Change) => void>();

vi.mock('$app/navigation', () => ({ goto: vi.fn(), invalidateAll: vi.fn(async () => {}) }));
vi.mock('#lib/reader/store.js', async (original) => ({
	...(await original()),
	watch: (listener: (change: Change) => void) => {
		listeners.add(listener);
		return () => listeners.delete(listener);
	},
	keptArticles: async () => new Map()
}));

const link = (id: number) => ({
	id,
	feed_id: null,
	source: '',
	url: `https://example.com/${id}`,
	title: `Link ${id}`,
	summary: '',
	time: id,
	read: false,
	saved_id: id,
	direct: true,
	link: true,
	pending: false,
	memo: '',
	remind_on: null,
	remind_status: null
});

let links = [link(2), link(1)];
/** The held answer of a delete or "read all". */
let answer: (status: number) => Promise<void>;
let mounted: ReturnType<typeof mount> | undefined;

const settle = async () => {
	for (let turn = 0; turn < 5; turn++) await new Promise((resolve) => setTimeout(resolve));
	flushSync();
};
const json = (body: object, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
	links = [link(2), link(1)];
	vi.stubGlobal('fetch', async (path: string, init?: RequestInit) => {
		const method = init?.method ?? 'GET';
		if (method === 'GET') {
			const unread = links.filter((each) => !each.read).length;
			return json({ items: links, next_cursor: null, time: 10, unread, has_saved: false });
		}
		return new Promise<Response>((reply) => {
			answer = async (status) => {
				if (status < 300 && method === 'DELETE') {
					links = links.filter((each) => !path.endsWith(`/${each.id}`));
				}
				if (status < 300 && method === 'POST') links = links.map((l) => ({ ...l, read: true }));
				reply(json(status < 300 ? {} : { error: 'broken' }, status));
				await settle();
			};
		});
	});
});
afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = undefined;
	listeners.clear();
	document.body.innerHTML = '';
	vi.unstubAllGlobals();
});

const button = (name: string | RegExp) => {
	const found = [...document.querySelectorAll('button')].find((each) => {
		const text = each.getAttribute('aria-label') ?? each.textContent?.trim() ?? '';
		return typeof name === 'string' ? text === name : name.test(text);
	});
	if (!found) throw new Error(`No button ${name}`);
	return found;
};
const press = async (element: HTMLElement) => {
	element.click();
	await settle();
};
const confirm = () =>
	press(
		[...document.querySelectorAll<HTMLButtonElement>('[role=alertdialog] button')].at(-1) as never
	);
const text = () => document.body.textContent ?? '';
/** The titles of the rows on screen. */
const titles = () =>
	[...document.querySelectorAll('li bdi')]
		.map((each) => each.textContent?.trim() ?? '')
		.filter((each) => each.startsWith('Link '));
const otherAccount = async () => {
	links = [link(9)];
	for (const listener of listeners) listener({ account: 'b' });
	await settle();
};

describe('the links screen', () => {
	const open = async () => {
		mounted = mount(Links, { target: document.body, props: { data: { account: 'a' } } });
		await settle();
	};
	// The same account, and a new list.
	const switchTab = () =>
		press(
			[...document.querySelectorAll<HTMLElement>('[role=tab]')].find(
				(tab) => tab.getAttribute('aria-selected') === 'false'
			) as HTMLElement
		);

	it('applies a delete answered after a change of tab', async () => {
		await open();
		await press(button('Delete: Link 2'));
		await confirm();
		await switchTab();
		expect(text()).toContain('Link 2');

		await answer(200);

		expect(titles()).not.toContain('Link 2');
		expect(text()).toContain('Deleted.');
	});

	it('shows a delete that failed after a change of tab', async () => {
		await open();
		await press(button('Delete: Link 2'));
		await confirm();
		await switchTab();

		await answer(500);

		expect(document.getElementById('item-2')?.textContent).toContain(FAILED);
	});

	it('reads again after "read all" answered after a change of tab', async () => {
		await open();
		await press(button('Mark all read'));
		await confirm();
		await switchTab();

		await answer(200);

		expect(text()).toContain('Marked as read.');
		expect(document.querySelector('h1')?.textContent).toContain('0');
	});

	it('shows "read all" that failed after a change of tab', async () => {
		await open();
		await press(button('Mark all read'));
		await confirm();
		await switchTab();

		await answer(500);

		expect(document.querySelector('[role=alert]')?.textContent).toContain(FAILED);
	});

	it.each([200, 500])('says nothing of a delete of another account (%i)', async (status) => {
		await open();
		await press(button('Delete: Link 2'));
		await confirm();
		await otherAccount();

		await answer(status);

		expect(titles()).toEqual(['Link 9']);
		expect(text()).not.toContain('Deleted.');
		expect(text()).not.toContain(FAILED);
	});

	it.each([200, 500])('says nothing of "read all" of another account (%i)', async (status) => {
		await open();
		await press(button('Mark all read'));
		await confirm();
		await otherAccount();

		await answer(status);

		expect(text()).not.toContain('Marked as read.');
		expect(text()).not.toContain(FAILED);
	});
});

describe('the addresses of the Reader', () => {
	const props = $state({ account: 'a', offline: false });
	const open = async () => {
		props.offline = false;
		mounted = mount(ReaderLinks, { target: document.body, props });
		await settle();
	};
	// The same account, and a new list: the server was out of reach for a moment.
	const readAgain = async () => {
		props.offline = true;
		await settle();
		props.offline = false;
		await settle();
	};

	it('has the keep icon of a link just left of its trash icon', async () => {
		await open();

		const keep = button('Keep in Reader: Link 2');

		expect(keep.textContent?.trim()).toBe('');
		expect(keep.nextElementSibling).toBe(button('Delete: Link 2'));
	});

	it.each([
		[200, 'Deleted.'],
		[500, FAILED]
	])('applies a delete answered after the list was read again (%i)', async (status, said) => {
		await open();
		await press(button('Delete: Link 2'));
		await confirm();
		await readAgain();

		await answer(status);

		expect(text()).toContain(said);
		expect(titles().includes('Link 2')).toBe(status === 500);
	});

	it('says nothing of a delete of another account', async () => {
		await open();
		await press(button('Delete: Link 2'));
		await confirm();
		await otherAccount();

		await answer(200);

		expect(titles()).toEqual(['Link 9']);
		expect(text()).not.toContain('Deleted.');
	});
});

describe.each([
	['links', Links],
	['posts', Posts]
] as const)('refreshing the %s screen in the home screen app', (_, Screen) => {
	beforeEach(() => {
		Object.defineProperty(navigator, 'standalone', { value: true, configurable: true });
	});
	afterEach(() => void Reflect.deleteProperty(navigator, 'standalone'));

	it('keeps the list on screen and says when reading it again failed', async () => {
		let held: ((reply: Response) => void) | undefined;
		let hold = false;
		vi.stubGlobal('fetch', async (path: string) => {
			if (path.startsWith('/api/feeds')) return json({ feeds: [] });
			if (hold) return new Promise<Response>((reply) => (held = reply));
			return json({ items: links, next_cursor: null, time: 10, unread: 2, has_saved: true });
		});
		mounted = mount(Screen, { target: document.body, props: {} });
		await settle();
		hold = true;

		await press(button('Refresh'));
		expect(titles()).toEqual(['Link 2', 'Link 1']);
		held!(json({ error: 'broken' }, 503));
		await settle();

		expect(titles()).toEqual(['Link 2', 'Link 1']);
		expect(text()).toContain('Could not refresh.');
	});

	it('rests while "read all" is being confirmed', async () => {
		let reads = 0;
		vi.stubGlobal('fetch', async (path: string) => {
			if (path.startsWith('/api/feeds')) return json({ feeds: [] });
			reads++;
			return json({ items: links, next_cursor: null, time: 10, unread: 2, has_saved: true });
		});
		mounted = mount(Screen, { target: document.body, props: {} });
		await settle();

		await press(button('Mark all read'));
		await press(button('Refresh'));

		expect(reads).toBe(1);
	});
});

describe('refreshing while a link is being edited', () => {
	afterEach(() => void Reflect.deleteProperty(navigator, 'standalone'));

	it('rests while the editor is open, and works again once its row is gone', async () => {
		Object.defineProperty(navigator, 'standalone', { value: true, configurable: true });
		let reads = 0;
		let rows = [link(2), link(1)];
		vi.stubGlobal('fetch', async (_: string, init?: RequestInit) => {
			if (init?.method === 'DELETE') {
				rows = [link(1)];
				return json({});
			}
			reads++;
			const remind = { connected: true, waiting: false, time: '08:30' };
			return json({ items: rows, next_cursor: null, time: 10, unread: 2, has_saved: true, remind });
		});
		mounted = mount(Links, { target: document.body, props: {} });
		await settle();
		await press(button('Edit memo and reminder: Link 2'));

		await press(button('Refresh'));
		expect(reads).toBe(1);

		await press(button(/^Delete.*Link 2/));
		await confirm();
		await press(button('Refresh'));

		expect(reads).toBe(2);
	});
});
