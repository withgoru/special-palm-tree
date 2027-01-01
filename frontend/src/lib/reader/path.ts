/**
 * The query of a kept article on /reader. tab: the tab of /reader it was opened from, where
 * "Reader list" leads back to.
 */
export function articleQuery(id: string, tab?: 'addresses' | 'offline') {
	const query = `?item=${encodeURIComponent(id)}`;
	return tab ? `${query}&tab=${tab}` : query;
}
