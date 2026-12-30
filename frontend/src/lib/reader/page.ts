/** POST /api/items/{id}/page (backend/src/api/reader.py): the page as the site sent it. */

export type PageResult =
	{ ok: true; bytes: Uint8Array; charset?: string } | { ok: false; error: string };

/** error is the code of the API, or '' when there was no usable answer. */
export async function fetchPage(fetcher: typeof fetch, id: number): Promise<PageResult> {
	try {
		const response = await fetcher(`/api/items/${id}/page`, { method: 'POST' });
		if (response.status === 401) return { ok: false, error: 'unauthorized' };
		if (!response.ok) {
			const data = (await response.json().catch(() => null)) as { error?: unknown } | null;
			return { ok: false, error: typeof data?.error === 'string' ? data.error : '' };
		}
		const type = response.headers.get('Content-Type') ?? '';
		return {
			ok: true,
			bytes: new Uint8Array(await response.arrayBuffer()),
			charset: /charset=([A-Za-z0-9_-]{1,40})/i.exec(type)?.[1]
		};
	} catch {
		return { ok: false, error: '' };
	}
}
