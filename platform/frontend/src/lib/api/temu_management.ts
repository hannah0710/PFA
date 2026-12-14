import { i18n } from '$lib/i18n.svelte';
import { download, query, request } from './http';

export type Region = 'NJ' | 'CA';
export type Status = 'purchase' | 'transfer' | 'to_retail' | 'incoming' | 'ok' | 'inactive' | 'missing';

export interface Cell {
	retail_on_hand: number;
	retail_booking_incoming: number;
	retail_transfer_incoming: number;
	retail_incoming: number;
	wholesale_on_hand: number;
	wholesale_incoming: number;
	wholesale_locked: number;
	wholesale_locked_expected: number;
}

export interface Action {
	kind: Exclude<Status, 'ok' | 'inactive' | 'missing'>;
	region: Region;
	from: string;
	pool?: 'retail' | 'wholesale';
	qty: number;
	gap: number;
	cover_days: number | null;
	text: string;
}

export interface SkuRow {
	sku: string;
	name: string;
	brand: string;
	batch: number | null;
	retail_skus: string[];
	found: boolean;
	warehouses: Record<string, Cell>;
	regions: Record<Region, Cell> | null;
	sales: { sale_7: number; sale_30: number; avg_7: number; avg_30: number; case_rate: number | null } | null;
	daily: number;
	cover_days: number | null;
	listings: number[];
	alive_listings: number;
	status: Status;
	actions: Action[];
}

export interface Capacity {
	retail: number | null;
	with_wholesale: number | null;
}

export interface Listing {
	listing_no: number;
	temu_sku_id: string;
	name: string;
	item_no: string;
	batch: number | null;
	brand: string;
	pack: number | null;
	type: string;
	components: { sku: string; units: number }[];
	warning: string;
	length_in: number | null;
	width_in: number | null;
	height_in: number | null;
	weight_lb: number | null;
	weight_oz: number | null;
	alive: boolean;
	note: string;
	updated_at: string | null;
	capacity: Record<Region, Capacity>;
	weight_total_lb: number | null;
}

export interface PullInfo {
	id: number;
	pulled_at: string;
	requests: number;
	skus: number;
	found: number;
	warnings: string[];
}

export interface Result {
	pull: PullInfo | null;
	warehouses: string[];
	regions: Region[];
	skus: SkuRow[];
	listings: Listing[];
	counts: Partial<Record<Status, number>>;
	settings: Record<string, unknown>;
}

export interface Edit {
	id: number;
	listing_no: number;
	at: string;
	field: string;
	old: string | null;
	new: string | null;
}

export interface Job {
	id: string;
	status: 'running' | 'done' | 'failed';
	stage: string;
	done: number;
	total: number;
	message: string;
}

export interface SettingField {
	name: string;
	label: string;
	help: string;
	group: string;
	unit: string;
}

export interface Meta {
	logged_in: boolean;
	running: Job | null;
	db_path: string;
	settings_groups: { group: string; fields: SettingField[] }[];
}

export interface ImportResult {
	products: number;
	listings: number;
	new_listings: number;
	updated_listings: number;
	warnings: string[];
}

export type Settings = Record<string, unknown>;
export type ListingChanges = Partial<
	Pick<Listing, 'length_in' | 'width_in' | 'height_in' | 'weight_lb' | 'weight_oz' | 'alive' | 'note'>
>;

const BASE = '/api/temu_management';

export const api = {
	meta: () => request<Meta>('GET', `${BASE}/meta`),
	pulls: () => request<PullInfo[]>('GET', `${BASE}/pulls`),
	result: (pull?: number | null) => request<Result>('GET', `${BASE}/result${query({ pull })}`),
	fetch: () => request<Job>('POST', `${BASE}/fetch`),
	job: (id: string) => request<Job>('GET', `${BASE}/jobs/${id}`),
	editListing: (no: number, changes: ListingChanges) => request<Listing>('PATCH', `${BASE}/listings/${no}`, changes),
	listingEdits: (no: number) => request<Edit[]>('GET', `${BASE}/listings/${no}/edits`),
	async importWorkbook(file: File): Promise<ImportResult> {
		const res = await fetch(`${BASE}/import`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/octet-stream', 'X-Lang': i18n.lang },
			body: file
		});
		const json = await res.json().catch(() => null);
		if (!res.ok) throw new Error(typeof json?.detail === 'string' ? json.detail : `HTTP ${res.status}`);
		return json as ImportResult;
	},
	settings: () => request<{ current: Settings; defaults: Settings }>('GET', `${BASE}/settings`),
	saveSettings: (s: Settings) => request<{ current: Settings; defaults: Settings }>('PUT', `${BASE}/settings`, s),
	resetSettings: () => request<{ current: Settings; defaults: Settings }>('POST', `${BASE}/settings/reset`),
	exportUrl: (pull?: number | null) => `${BASE}/export${download({ pull })}`
};
