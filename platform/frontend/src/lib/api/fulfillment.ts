import { download, query, request } from './http';

export type Sort = 'ship_date' | 'big_customer_cancel';

export interface OrderItem {
	item: string;
	name: string;
	quantity: number;
	case_pack: number;
	cases: number | null;
	/** Ready orders only: locked on hand, and what B has to lock from free stock. */
	lock_on_hand?: number;
	from_free?: number;
}

export interface OrderView {
	number: string;
	agent_no: string;
	id: string;
	ship_date: string | null;
	cancel_date: string | null;
	overdue_days: number;
	past_cancel: boolean;
	customer: string;
	big_customer: boolean;
	rep: string;
	corp: string;
	po_number: string;
	pieces: number;
	pallets: number;
	amount: number;
	arrival_status: string;
	note: string;
	tier: string;
	line: string;
	order_status: string;
	wait_audit: boolean;
	items: OrderItem[];
	cases: number;
	cases_complete: boolean;
}

export interface ReadyOrder extends OrderView {
	needs_lock: boolean;
	to_lock: { item: string; name: string; quantity: number; lock_on_hand: number; from_free: number }[];
	lock_note: string;
}

export interface ContentRow {
	item: string;
	name: string;
	quantity: number | null;
	locked: number | null;
	unlocked: number | null;
	to_c_orders: number;
}

export interface PickupRow {
	seq: number | null;
	kind: 'pick' | 'waiting_others' | 'idle';
	key: string;
	container: string;
	loading_order: string;
	eta: string | null;
	eta_passed: boolean;
	arrived_on: string | null;
	orders: number;
	overdue: number;
	customers: { name: string; orders: number; earliest_ship: string | null }[];
	earliest_ship: string | null;
	earliest_big_cancel: string | null;
	new_ready: string[];
	new_ready_count: number;
	cumulative: number;
	past_cancel: string[];
	order_lines: string[];
	waiting_orders: string[];
	contents: ContentRow[];
	contents_text: string;
}

export interface GapLine {
	item: string;
	name: string;
	remaining: number;
	locked: number;
	state: string;
	state_zh: string;
	containers: string[];
	arrived: string[];
	stale: string[];
	alternatives: { container: string; unlocked: number; eta: string | null }[];
	by_item: { container: string; pieces: number }[];
}

export interface COrder extends OrderView {
	status: 'ready' | 'partial' | 'waiting';
	status_zh: string;
	lines: GapLine[];
}

export interface Result {
	run: {
		id: string;
		warehouse: string;
		pulled_at: string;
		as_of: string;
		source: string;
		horizon_days: number;
		requests: number;
		warnings: string[];
	};
	window_days: number;
	sort: Sort;
	arrived: { mode: 'eta' | 'list'; entries: number; errors: { line: number; text: string }[]; unmatched: string[]; count: number; grace_days: number };
	summary: {
		orders: number;
		excluded: Record<string, number>;
		A: number;
		B: number;
		C: number;
		ready: number;
		partial: number;
		waiting: number;
		overdue_now: number;
		containers: number;
		past_cancel: string[];
		stale_locks: number;
		wait_audit: number;
		wait_audit_by_item: number;
		wait_audit_big_only: boolean;
		later_locked: number;
	};
	ready_now: ReadyOrder[];
	later_locked: OrderView[];
	pickup: PickupRow[];
	c_orders: COrder[];
	anomalies: {
		stale_locks: {
			order: string;
			item: string;
			quantity: number;
			eta: string | null;
			container: string;
			loading_order: string;
			shipment: string;
			status: string;
		}[];
		status_mismatch: { order: string; header: string; tier: string }[];
	};
	diff: { previous: string | null; gone: OrderView[]; new: number };
}

export interface Job {
	id: string;
	status: 'running' | 'done' | 'failed';
	stage: string;
	done: number;
	total: number;
	message: string;
	result: string | null;
	label: string;
}

export interface FieldMeta {
	name: string;
	label: string;
	help: string;
	unit: string;
	group: string;
	choices?: Record<string, string>;
}

export interface Meta {
	warehouses: string[];
	logged_in: boolean;
	running: Job | null;
	settings_groups: { group: string; fields: FieldMeta[] }[];
}

export type Settings = Record<string, string | number | boolean>;

export interface RunInfo {
	id: string;
	warehouse: string;
	pulled_at: string;
	source: string;
	orders: number;
}

const BASE = '/api/fulfillment';

export const api = {
	meta: () => request<Meta>('GET', `${BASE}/meta`),
	runs: (warehouse?: string) => request<RunInfo[]>('GET', `${BASE}/runs${query({ warehouse })}`),
	result: (p: { run?: string | null; warehouse?: string; window?: number | null; sort?: Sort | null }) =>
		request<Result>('GET', `${BASE}/result${query(p)}`),
	fetch: (warehouse: string) => request<Job>('POST', `${BASE}/fetch`, { warehouse }),
	job: (id: string) => request<Job>('GET', `${BASE}/jobs/${id}`),
	arrived: (warehouse: string) =>
		request<{ text: string; entries: number; errors: { line: number; text: string }[] }>(
			'GET',
			`${BASE}/arrived${query({ warehouse })}`
		),
	saveArrived: (warehouse: string, text: string) =>
		request<{ text: string; entries: number; errors: { line: number; text: string }[] }>('PUT', `${BASE}/arrived`, {
			warehouse,
			text
		}),
	settings: () => request<{ current: Settings; defaults: Settings }>('GET', `${BASE}/settings`),
	saveSettings: (s: Settings) => request<{ current: Settings; defaults: Settings }>('PUT', `${BASE}/settings`, s),
	resetSettings: () => request<{ current: Settings; defaults: Settings }>('POST', `${BASE}/settings/reset`),
	trial: (s: Settings, run?: string | null) =>
		request<{ trial: Result['summary']; saved: Result['summary'] }>('POST', `${BASE}/trial${query({ run })}`, s),
	exportUrl: (p: { version: 'warehouse' | 'sales'; run?: string | null; window?: number | null; sort?: Sort | null }) =>
		`${BASE}/export${download(p)}`
};
