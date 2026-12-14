import { download, query, request } from './http';

export type Region = 'NJ' | 'CA';
export type Window = '7' | '30';
export type Status = 'purchase' | 'transfer' | 'to_retail' | 'ok' | 'inactive' | 'missing';

export interface Cell {
	retail_available: number;
	wait_receive: number;
	outbounding: number;
	abnormal: number;
	wholesale_available: number;
	wholesale_locked: number;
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
	/** res.pfa.com picture without size; add '!200x200' / '!800x800' */
	image: string;
	brand: string;
	batch: number | null;
	retail_skus: string[];
	case_rate: number | null;
	found: boolean;
	warehouses: Record<string, Cell>;
	regions: Record<Region, Cell> | null;
	sales: Record<Window, Record<Region, number>>;
	daily: Record<Region, number>;
	cover_days: Record<Region, number | null>;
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
	id: number;
	listing_no: number | null;
	temu_sku_id: string;
	name: string;
	item_no: string;
	batch: number | null;
	brand: string;
	pack: number | null;
	type: string;
	components: { sku: string; units: number }[];
	warning: string;
	in_sheet: boolean;
	length_in: number | null;
	width_in: number | null;
	height_in: number | null;
	weight_lb: number | null;
	weight_oz: number | null;
	alive: boolean;
	note: string;
	updated_at: string | null;
	/** edited here, not yet written to the sheet's Listing Specs tab */
	spec_dirty: boolean;
	capacity: Record<Region, Capacity>;
	weight_total_lb: number | null;
	sold: Record<Window, number>;
	/** the pictures of the SKUs in it */
	images: string[];
}

export interface PullInfo {
	id: number;
	pulled_at: string;
	requests: number;
	stock_rows: number;
	orders: number;
	warnings: string[];
}

export interface SyncInfo {
	at: string;
	products: number;
	listings: number;
	added: number;
	removed: number;
	warnings: string[];
}

export interface Result {
	pull: PullInfo | null;
	sync: SyncInfo | null;
	warehouses: string[];
	regions: Region[];
	skus: SkuRow[];
	/** SKU → picture */
	images: Record<string, string>;
	listings: Listing[];
	counts: Partial<Record<Status, number>>;
	orders_counted: number;
	unknown_listings: { temu_sku_id: string; name: string; sold_30: number }[];
	unknown_items: Record<string, number>;
	settings: Record<string, unknown>;
}

export interface OrderItem {
	id: string;
	product_number: string;
	product_name: string;
	quantity: number;
}

export interface OrderLine {
	id: string;
	shop_sku: string;
	shop_name: string;
	product_number: string;
	quantity: number;
	items: OrderItem[];
}

export interface Order {
	id: string;
	number: string;
	shop: string;
	platform: string;
	warehouse: string;
	status: number | null;
	status_name: string;
	created_at: string | null;
	confirmed_at: string | null;
	delivered_at: string | null;
	lines: OrderLine[];
}

export interface Parcel {
	sets: number;
	/** how many sets along the parcel's L, W, H */
	grid: [number, number, number];
	/** the set's own dimensions along the parcel's L, W, H */
	set_turned: [number, number, number];
	length: number;
	width: number;
	height: number;
	actual_lb: number;
	dim_lb: number;
	billable_lb: number;
	spare_slots: number;
	length_girth: number;
}

export interface PackPlan {
	sets: number;
	set_size: [number, number, number];
	set_weight_lb: number;
	parcels: Parcel[];
	alternatives: Parcel[];
	billable_lb: number;
	actual_lb: number;
	separately_billable_lb: number;
	single_set: Parcel;
	saved_lb: number;
	limits: {
		dim_divisor: number;
		padding_in: number;
		box_weight_lb: number;
		max_length_in: number;
		max_length_girth_in: number;
		max_weight_lb: number;
	};
}

export interface Edit {
	id: number;
	listing_id: number;
	at: string;
	field: string;
	old: string | null;
	new: string | null;
	source: 'page' | 'sheet';
}

/** where a saved edit stands: in the sheet, waiting for the next sync, or sheet sync not set up */
export type SheetStatus = 'synced' | 'pending' | 'off';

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
	my168_logged_in: boolean;
	running: Job | null;
	db_path: string;
	sheet_url: string;
	specs_on: boolean;
	specs_pending: number;
	settings_groups: { group: string; fields: SettingField[] }[];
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
	orders: (days: number) => request<Order[]>('GET', `${BASE}/orders${query({ days })}`),
	sync: () => request<SyncInfo>('POST', `${BASE}/sync`),
	fetch: () => request<Job>('POST', `${BASE}/fetch`),
	job: (id: string) => request<Job>('GET', `${BASE}/jobs/${id}`),
	editListing: (id: number, changes: ListingChanges) =>
		request<Listing & { sheet: SheetStatus }>('PATCH', `${BASE}/listings/${id}`, changes),
	specsPushAll: () => request<{ written: number }>('POST', `${BASE}/specs/push-all`),
	specsSync: () => request<{ pushed: number; rows: number; updated: number; unmatched: number }>('POST', `${BASE}/specs/sync`),
	specsScript: () => request<{ code: string }>('GET', `${BASE}/specs/script`),
	pack: (id: number, sets: number) => request<PackPlan>('GET', `${BASE}/listings/${id}/pack${query({ sets })}`),
	listingEdits: (id: number) => request<Edit[]>('GET', `${BASE}/listings/${id}/edits`),
	settings: () => request<{ current: Settings; defaults: Settings }>('GET', `${BASE}/settings`),
	saveSettings: (s: Settings) => request<{ current: Settings; defaults: Settings }>('PUT', `${BASE}/settings`, s),
	resetSettings: () => request<{ current: Settings; defaults: Settings }>('POST', `${BASE}/settings/reset`),
	exportUrl: (pull?: number | null) => `${BASE}/export${download({ pull })}`
};
