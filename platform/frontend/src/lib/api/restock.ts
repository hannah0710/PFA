import { i18n } from '$lib/i18n.svelte';
import { download, query, request } from './http';
import type { Job } from './fulfillment';

export interface TabSummary {
	label: string;
	count: number;
	cases: number;
	pcs: number;
	urgent: number;
}

export interface Summary {
	tabs: Record<string, TabSummary>;
	p0: number;
	p1: number;
	hints: Record<string, number>;
	listing: number;
	attention: number;
	boss: number;
}

export interface Pending {
	pulled: boolean;
	pulled_at?: string | null;
	orders?: number;
	dropped?: number;
	reduced?: number;
	lines?: {
		order: string;
		trade: string;
		warehouse: string;
		item: string;
		quantity: number;
		deducted: number;
		matched: string[];
		why: string;
	}[];
}

export interface Overview {
	day: string;
	products: number;
	jewelry: number;
	latest_recorded: boolean;
	settings_source: string;
	stale: [number, number, string] | null;
	summary: Summary;
	notes: string[];
	order_verdicts: { label: string; count: number }[];
	pending: Pending;
}

export interface ActionRow {
	code: string;
	sku: string;
	product_id: string;
	name: string;
	thumb: string | null;
	status: string;
	basis: string;
	action: string;
	tab: string;
	zh: string;
	tier: string;
	sales_rank: number | null;
	from: string;
	to: string;
	quantity: number | null;
	system_quantity: number | null;
	cases: number | null;
	source: string;
	note: string;
	listing: string;
	reason: string;
	details: [string, string][];
}

export interface Actions {
	day: string;
	rows: ActionRow[];
	boss_text: string;
	boss_lines: number;
	pending: Pending;
	release_orders: { pulled: boolean; pulled_at?: string; codes?: number; orders?: number };
}

export interface BossPreview {
	day: string;
	lines: {
		line_no: number;
		text: string;
		warehouse: string;
		operation: string;
		code: string;
		quantity: number | null;
		cases: number | null;
		/** 'pc' = written in pieces, 'cs' = written in cases */
		unit: 'pc' | 'cs';
		urgent: boolean;
		note: string;
		source: string;
	}[];
	errors: { line: number; text: string; why: string }[];
}

export interface Attention {
	day: string;
	hints: { type: string; code: string; name: string; region: string; sales_rank: number | null; text: string }[];
	listing: { code: string; name: string; region: string; sales_rank: number | null; text: string }[];
	gaps: {
		code: string;
		name: string;
		region: string;
		type: string;
		tier: string;
		sales_rank: number | null;
		gap: number | null;
		cover_days: string;
		reason: string;
	}[];
}

export interface FieldMeta {
	name: string;
	label: string;
	help: string;
	unit: string;
	group: string;
}

export type Settings = Record<string, string | number | boolean>;

export interface SettingsResponse {
	current: Settings;
	defaults: Settings;
	groups: { group: string; fields: FieldMeta[] }[];
	lists: [string, string][];
}

export interface TrialRow {
	label: string;
	count: [number, number];
	pcs: [number, number];
	added: string[];
	removed: string[];
}

export interface PullEntry {
	at: string;
	kind: string;
	rows?: number;
	total?: number;
	pending_orders?: number;
	codes?: number;
	orders?: number;
	action?: string;
	lines?: number;
	replaced?: string | null;
}

export interface HistoryDay {
	day: string;
	snapshot: boolean;
	boss: boolean;
	pulls: PullEntry[];
}

export interface Meta {
	days: string[];
	tabs: { key: string; label: string }[];
	warehouses: { code: string; name: string }[];
	job: Job | null;
	logged_in: boolean;
}

const BASE = '/api/restock';

export const restockApi = {
	meta: () => request<Meta>('GET', `${BASE}/meta`),
	overview: (d?: string | null) => request<Overview>('GET', `${BASE}/overview${query({ d })}`),
	actions: (d?: string | null) => request<Actions>('GET', `${BASE}/actions${query({ d })}`),
	attention: (d?: string | null) => request<Attention>('GET', `${BASE}/attention${query({ d })}`),
	bossPreview: (d: string, text: string) => request<BossPreview>('POST', `${BASE}/boss/preview`, { d, text }),
	bossApply: (d: string, text: string) => request<{ day: string; lines: number }>('PUT', `${BASE}/boss`, { d, text }),
	settings: () => request<SettingsResponse>('GET', `${BASE}/settings`),
	saveSettings: (s: Settings, d?: string | null) => request<SettingsResponse>('PUT', `${BASE}/settings${query({ d })}`, s),
	resetSettings: (d?: string | null) => request<SettingsResponse>('POST', `${BASE}/settings/reset${query({ d })}`),
	trial: (s: Settings, d?: string | null) =>
		request<{ day: string; rows: TrialRow[] }>('POST', `${BASE}/settings/trial${query({ d })}`, s),
	recompute: (d: string) => request<{ day: string }>('POST', `${BASE}/recompute`, { d }),
	history: () => request<HistoryDay[]>('GET', `${BASE}/history`),
	fetch: () => request<Job>('POST', `${BASE}/fetch`),
	fetchPending: (d: string) => request<Job>('POST', `${BASE}/pending/fetch`, { d }),
	fetchReleaseOrders: (d: string) => request<Job>('POST', `${BASE}/release-orders/fetch`, { d }),
	job: (id: string) => request<Job>('GET', `${BASE}/jobs/${id}`),
	exportUrl: (d: string) => `${BASE}/export${download({ d })}`,
	/** Just the list 操作清单 shows under these filters. */
	exportListUrl: (d: string, f: { wh: string[]; tab: string[]; all: boolean; onlyBoss: boolean }) => {
		const sp = new URLSearchParams({ d, scope: 'filtered', all: f.all ? '1' : '0', only_boss: f.onlyBoss ? '1' : '0', lang: i18n.lang });
		for (const w of f.wh) sp.append('wh', w);
		for (const t of f.tab) sp.append('tab', t);
		return `${BASE}/export?${sp}`;
	}
};
