import { download, query, request } from './http';

export type Channel = 'self' | 'quote' | 'staff';
export type Outcome = 'completed' | 'canceled' | 'open';
export type CancelReason = 'timeout' | 'customer' | 'internal';

export interface Money {
	amount: number;
	aov: number | null;
	margin: number | null;
	freight_share: number | null;
}

export interface Outcomes {
	orders: number;
	completed: number;
	canceled: number;
	open: number;
	/** completed / (completed + canceled) */
	completion_rate: number | null;
	paid: number;
	paid_rate: number | null;
	cancel_reasons: Record<CancelReason, number>;
	customers: number;
	created: Money;
	done: Money;
	lead_median: number | null;
	lead_p90: number | null;
}

export interface Bucket {
	/** the day, or the Monday of the week */
	day: string;
	channels: Record<Channel, number>;
	total: number;
	completed: number;
	canceled: number;
	open: number;
	completion_rate: number | null;
	amount_done: number;
	customers: number;
	new_customers: number;
}

export interface LeadGroup {
	name: string;
	label?: string;
	orders: number;
	median: number | null;
	p90: number | null;
	on_target: number | null;
}

export interface Stage {
	key: string;
	label: string;
	span: string;
	median: number | null;
	p90: number | null;
	mean: number | null;
}

export interface OrderRow {
	id: string;
	number: string;
	customer: string;
	customer_id: string;
	state: string;
	channel: Channel;
	quote_number: string;
	creator: string;
	rep: string;
	status: string;
	outcome: Outcome;
	cancel_reason: CancelReason | '';
	canceled_by: string;
	term: string;
	transport: string;
	warehouse: string;
	amount: number;
	margin: number | null;
	freight: number;
	pieces: number;
	paid: boolean;
	partial: boolean;
	collected: number;
	pay_method: string;
	refunded: number;
	/** local times in the settings' time zone, minutes */
	created_at: string;
	paid_at: string | null;
	ready_at: string | null;
	completed_at: string | null;
	released_at: string | null;
	picked_at: string | null;
	shipped_at: string | null;
	wms_number: string;
	wms_status: string;
	canceled_at: string | null;
	ship_date: string | null;
	pay_by: string | null;
	lead_days: number | null;
	waiting_days: number | null;
	age_hours: number;
	touched_by: string[];
	price_changed: boolean;
	stock_issue: string;
	external: string;
}

export interface CustomerRow {
	customer_id: string;
	customer: string;
	code: string;
	state: string;
	city: string;
	first_order: string;
	first_channel: Channel;
	last_order: string;
	days_since_last: number;
	orders: number;
	completed: number;
	canceled: number;
	open: number;
	amount_done: number;
	channels: Record<Channel, number>;
	orders_in_range: number;
	new_in_range: boolean;
	repeat: boolean;
}

export interface Result {
	run: {
		id: string;
		pulled_at: string;
		as_of: string;
		requests: number;
		warnings: string[];
		payments_read: boolean;
		wms_read: boolean;
		total: number;
		login_corp: string;
	};
	range: {
		start: string;
		end: string;
		step: 'day' | 'week';
		launch: string;
		days: number;
		timezone: string;
		backlog_days: number;
	};
	channels: Record<Channel, string>;
	outcomes: Record<Outcome, string>;
	cancel_reasons: Record<CancelReason, string>;
	excluded: { tests: number; customers: number };
	summary: Outcomes & {
		by_channel: Record<Channel, Outcomes>;
		sales_entered: number;
		self_share: number | null;
		per_day: number;
	};
	series: Bucket[];
	weeks: Bucket[];
	funnel: {
		placed: number;
		paid: number;
		completed: number;
		open: number;
		touched: number;
		touched_rate: number | null;
		online_paid: number;
		online_pay_hours_median: number | null;
		offline_pay_days_median: number | null;
		methods: [string, number][];
	};
	fulfillment: {
		orders: number;
		median: number | null;
		p90: number | null;
		mean: number | null;
		on_target: number | null;
		target_days: number;
		ship_date_met: number | null;
		ship_date_orders: number;
		buckets: { label: string; count: number }[];
		by_channel: LeadGroup[];
		by_warehouse: LeadGroup[];
		by_transport: LeadGroup[];
		stock_issues: number;
		from_wms: number;
		staged: number;
		stages: Stage[];
	};
	customers: {
		active: number;
		new: number;
		returning: number;
		with_completed: number;
		repeat: number;
		repeat_share: number | null;
		window_days: number;
		cohort: number;
		repurchased: number;
		repurchase_rate: number | null;
		gap_median: number | null;
		sales_first: number;
		migrated: number;
		migrated_rate: number | null;
	};
	customer_rows: CustomerRow[];
	orders: OrderRow[];
	backlog: OrderRow[];
	unpaid: OrderRow[];
	stale_open: number;
	pipeline: [string, number][];
	by_creator: [string, number][];
	by_state: [string, number][];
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
	settings_groups: { group: string; fields: SettingField[] }[];
}

export type Settings = Record<string, unknown>;
export interface RunInfo {
	id: string;
	pulled_at: string;
	orders: number;
}

export interface Range {
	run?: string | null;
	start?: string | null;
	end?: string | null;
}

const BASE = '/api/pfacom';

export const api = {
	meta: () => request<Meta>('GET', `${BASE}/meta`),
	runs: () => request<RunInfo[]>('GET', `${BASE}/runs`),
	result: (r: Range) => request<Result>('GET', `${BASE}/result${query({ run: r.run, start: r.start, end: r.end })}`),
	fetch: () => request<Job>('POST', `${BASE}/fetch`),
	job: (id: string) => request<Job>('GET', `${BASE}/jobs/${id}`),
	settings: () => request<{ current: Settings; defaults: Settings }>('GET', `${BASE}/settings`),
	saveSettings: (s: Settings) => request<{ current: Settings; defaults: Settings }>('PUT', `${BASE}/settings`, s),
	resetSettings: () => request<{ current: Settings; defaults: Settings }>('POST', `${BASE}/settings/reset`),
	exportUrl: (r: Range) => `${BASE}/export${download({ run: r.run, start: r.start, end: r.end })}`
};
