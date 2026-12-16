// /api/temu_management/shipping: the 发货 → my168 and my168 商品 pages.

import { i18n, t } from '$lib/i18n.svelte';
import { ApiError, download, request } from './http';

export interface Line {
	item_id: string;
	sku_id: string;
	quantity: number;
	name: string;
	variation: string;
}

export interface Package {
	length_in: number;
	width_in: number;
	height_in: number;
	weight_oz: number;
	source: 'auto' | 'manual';
	problem: string;
	detail: string;
}

export interface Order {
	order_id: string;
	lines: Line[];
	status: string;
	recipient: string;
	city: string;
	state: string;
	zip: string;
	purchase_date: string;
	latest_ship: string;
	tracking: string;
	warehouse: string;
	warehouse_source: '' | 'auto' | 'manual';
	warehouse_note: string;
	package: Package;
	label_pages: number[];
	my168_id: string;
	imported: boolean;
	labeled: boolean;
	confirmed: boolean;
	my168_status: string;
	error: string;
	skip: boolean;
	/** why it can't go to my168 yet ('' = ready) */
	blocked: string;
	needs: Record<string, number>;
	stock: Record<string, Record<string, number>>;
}

export interface Batch {
	id: string;
	created_at: string;
	report_name: string;
	orders: Order[];
	sku_map: Record<string, { retail: string; item: string; quantity: number; name: string; unit_weight_g: number }[]>;
	missing_skus: string[];
	stock_at: string;
	label_file: string;
	unmatched_pages: number[];
	counts: {
		orders: number;
		no_package: number;
		no_warehouse: number;
		tracking: number;
		labels: number;
		ready: number;
		to_submit: number;
		imported: number;
		labeled: number;
		confirmed: number;
		errors: number;
	};
}

export interface BatchInfo {
	id: string;
	created_at: string;
	report_name: string;
	orders: number;
	confirmed: number;
}

export interface Job {
	id: string;
	label: string;
	status: 'running' | 'done' | 'failed';
	stage: string;
	done: number;
	total: number;
	message: string;
}

export interface ShipMeta {
	my168_logged_in: boolean;
	running: Job | null;
	warehouses: string[];
}

export interface ListingEntry {
	listing_id: number;
	row: number;
	sku_id: string;
	title: string;
	item_no: string;
	pack: number | null;
	type: string;
	components: { item: string; retail: string; quantity: number }[];
	problem: string;
	status: 'missing' | 'exists' | 'different' | 'problem';
	my168?: { name: string; subs: { retail: string; quantity: number }[] };
}

export interface ProductsCheck {
	checked_at?: string;
	sync?: { at?: string } | null;
	rows?: ListingEntry[];
	results?: { sku_id: string; ok: boolean; message: string }[];
}

const BASE = '/api/temu_management/shipping';

/** multipart POST: files (and nothing else) under their field names. */
async function upload<T>(path: string, files: Record<string, File | null | undefined>): Promise<T> {
	const body = new FormData();
	for (const [k, f] of Object.entries(files)) if (f) body.append(k, f);
	const res = await fetch(path, { method: 'POST', headers: { 'X-Lang': i18n.lang }, body });
	const json = await res.json().catch(() => null);
	if (!res.ok) {
		const d = (json as { detail?: unknown } | null)?.detail;
		throw new ApiError(res.status, typeof d === 'string' ? d : t(`请求失败（${res.status}）`, `Request failed (${res.status})`));
	}
	return json as T;
}

export const api = {
	meta: () => request<ShipMeta>('GET', `${BASE}/meta`),
	job: (id: string) => request<Job>('GET', `/api/temu_management/jobs/${id}`),
	batches: () => request<BatchInfo[]>('GET', `${BASE}/batches`),
	newBatch: (file: File) => upload<Batch>(`${BASE}/batches`, { file }),
	batch: (id: string) => request<Batch>('GET', `${BASE}/batches/${id}`),
	patchOrder: (id: string, orderId: string, patch: Record<string, unknown>) =>
		request<Batch>('PATCH', `${BASE}/batches/${id}/orders/${encodeURIComponent(orderId)}`, patch),
	refresh: (id: string) => request<Batch>('POST', `${BASE}/batches/${id}/refresh`),
	prepare: (id: string, stock: boolean) => request<Job>('POST', `${BASE}/batches/${id}/prepare?stock=${stock}`),
	labels: (id: string, pdf: File | null, report: File | null) => upload<Batch>(`${BASE}/batches/${id}/labels`, { pdf, report }),
	submit: (id: string) => request<Job>('POST', `${BASE}/batches/${id}/submit`),
	confirm: (id: string, orderIds?: string[]) => request<Job>('POST', `${BASE}/batches/${id}/confirm`, { order_ids: orderIds ?? null }),
	purchaseListUrl: (id: string) => `${BASE}/batches/${id}/purchase-list${download({})}`,
	my168ImportUrl: (id: string) => `${BASE}/batches/${id}/my168-import${download({})}`,
	labelsPdfUrl: (id: string) => `${BASE}/batches/${id}/labels.pdf${download({})}`,

	products: () => request<ProductsCheck>('GET', `${BASE}/products`),
	checkProducts: () => request<Job>('POST', `${BASE}/products/check`),
	createProducts: (skuIds: string[]) => request<Job>('POST', `${BASE}/products/create`, { sku_ids: skuIds })
};
