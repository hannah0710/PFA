import { download, query, request } from './http';

export type Group = 'late' | 'stuck' | 'orders' | 'moved';
export type Severity = 'high' | 'medium' | 'low';
export type Level = 'ok' | 'busy' | 'over';

export interface OrderHit {
	order_number: string;
	customer: string;
	warehouse: string;
	status: string;
	/** the company the order belongs to (United Scents LLC, MY SALES LLC …) */
	corp: string;
	external_corp: string;
	item: string;
	quantity: number;
	ship_date: string | null;
	cancel_date: string | null;
}

export interface MoveOrder extends OrderHit {
	side: 'from' | 'to' | 'other';
	still_locked: boolean;
	/** when no longer on this container: where its lock is now, if seen */
	relocked_to: string;
	relocked_eta: string | null;
	relocked_quantity: number;
	/** the order's lock on this SKU at its warehouse now; null = none found */
	now: { status: string; ordered: number; locked: number; locked_transit: number } | null;
}

export interface Move {
	container_id: string;
	key: string;
	container: string;
	shipment: string;
	loading_order: string;
	at: string;
	operator: string;
	description: string;
	/** '' = not known (changed before the first pull that saw it) */
	from_warehouse: string;
	to_warehouse: string;
	warehouse_now: string;
	status_name: string;
	eta: string | null;
	arrived: string | null;
	lines: { item: string; name: string; pieces: number; locked: number; locked_before: number | null }[];
	orders: MoveOrder[];
	/** earlier changes of the same container in the window, newest first */
	earlier: { at: string; operator: string; from_warehouse: string; to_warehouse: string }[];
}

export interface ContainerLine {
	item: string;
	name: string;
	cases: number;
	pieces: number;
	received: number;
	locked: number;
	case_pack: number;
	related_order: string;
}

export interface ContainerRow {
	id: string;
	key: string;
	container: string;
	shipment: string;
	loading_order: string;
	note: string;
	warehouse: string;
	destination: string;
	origin: string;
	status: number;
	status_name: string;
	on_water: boolean;
	receiving: boolean;
	/** air / express parcel: no container, doesn't queue for unloading */
	parcel: boolean;
	departure: string | null;
	eta: string | null;
	arrive: string | null;
	arrived: string | null;
	days_left: number | null;
	stale: boolean;
	cases: number;
	pieces: number;
	pieces_received: number;
	volume: number;
	locked: number;
	sku_count: number;
	issues: Group[];
	orders: OrderHit[];
	lines: ContainerLine[];
}

export interface Day {
	day: string;
	capacity: number;
	arriving: string[];
	queue: number;
	unloaded: number;
	backlog: number;
	level: Level;
}

export interface Issue {
	group: Group;
	kind: string;
	severity: Severity;
	key: string;
	container_id: string;
	warehouse: string;
	title: string;
	detail: string;
	days: number;
	order_number: string;
}

export interface WarehouseCount {
	warehouse: string;
	on_water: number;
	receiving: number;
	arriving_soon: number;
}

export interface Result {
	run: {
		id: string;
		pulled_at: string;
		as_of: string;
		requests: number;
		warnings: string[];
		total: number;
	};
	summary: {
		on_water: number;
		receiving: number;
		arriving_soon: number;
		pieces_on_water: number;
		stale: number;
		parcels: number;
		issues: Record<Group, number>;
		pressure_days: number;
		moves: number;
		first_pressure_day: string | null;
		by_warehouse: WarehouseCount[];
	};
	warehouses: string[];
	weekdays: string[];
	containers: ContainerRow[];
	calendar: { warehouse: string; week: number[]; days: Day[] }[];
	issues: Issue[];
	moves: Move[];
	groups: Record<Group, string>;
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
	kind?: 'week' | 'week_by_warehouse';
}

export interface Meta {
	logged_in: boolean;
	running: Job | null;
	settings_groups: { group: string; fields: SettingField[] }[];
}

export type Settings = Record<string, unknown>;
export interface RunInfo {
	id: string;
	pulled_at: string;
	containers: number;
}

const BASE = '/api/transit';

export const api = {
	meta: () => request<Meta>('GET', `${BASE}/meta`),
	runs: () => request<RunInfo[]>('GET', `${BASE}/runs`),
	result: (run?: string | null) => request<Result>('GET', `${BASE}/result${query({ run })}`),
	fetch: () => request<Job>('POST', `${BASE}/fetch`),
	job: (id: string) => request<Job>('GET', `${BASE}/jobs/${id}`),
	settings: () => request<{ current: Settings; defaults: Settings }>('GET', `${BASE}/settings`),
	saveSettings: (s: Settings) => request<{ current: Settings; defaults: Settings }>('PUT', `${BASE}/settings`, s),
	resetSettings: () => request<{ current: Settings; defaults: Settings }>('POST', `${BASE}/settings/reset`),
	exportUrl: (run?: string | null) => `${BASE}/export${download({ run })}`
};
