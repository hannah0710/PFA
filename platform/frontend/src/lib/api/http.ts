// Same-origin /api: ./pfa web serves the pages and the API together, and the
// dev server proxies /api to the backend.

export class ApiError extends Error {
	constructor(
		public status: number,
		message: string
	) {
		super(message);
	}
}

function detail(body: unknown, status: number): string {
	const d = (body as { detail?: unknown } | null)?.detail;
	if (typeof d === 'string') return d;
	if (Array.isArray(d)) return d.map((e) => e?.msg ?? String(e)).join('；');
	return `请求失败（${status}）`;
}

export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
	const res = await fetch(path, {
		method,
		headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
		body: body === undefined ? undefined : JSON.stringify(body)
	});
	const json = await res.json().catch(() => null);
	if (!res.ok) throw new ApiError(res.status, detail(json, res.status));
	return json as T;
}

export function query(params: Record<string, string | number | null | undefined>): string {
	const sp = new URLSearchParams();
	for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== '') sp.set(k, String(v));
	const s = sp.toString();
	return s ? `?${s}` : '';
}
