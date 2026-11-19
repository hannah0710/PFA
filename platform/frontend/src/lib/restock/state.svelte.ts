// What every restock page shares: the available days, the chosen day, and
// the pull in progress. Each page loads its own data for `rs.day`.

import type { Job } from '$lib/api/fulfillment';
import { restockApi, type Meta } from '$lib/api/restock';
import { locale, onLang, t } from '$lib/i18n.svelte';

export const rs = $state({
	meta: null as Meta | null,
	day: null as string | null, // null = the latest
	job: null as Job | null,
	error: '',
	ready: false,
	version: 0 // bumped when data changes, so pages reload
});

// Tab names, notes, reasons and settings help come worded by the backend.
onLang(async () => {
	if (!rs.ready) return;
	try {
		rs.meta = await restockApi.meta();
	} catch {
		// the page keeps the old words until the next load
	}
	changed();
});

export async function init(): Promise<void> {
	if (rs.ready) return;
	try {
		rs.meta = await restockApi.meta();
		if (rs.meta.job) watch(rs.meta.job);
	} catch (e) {
		rs.error = e instanceof Error ? e.message : String(e);
	}
	rs.ready = true;
}

export function currentDay(): string | null {
	return rs.day ?? rs.meta?.days[0] ?? null;
}

export function changed(): void {
	rs.version += 1;
}

export async function startFetch(): Promise<void> {
	rs.error = '';
	try {
		watch(await restockApi.fetch());
	} catch (e) {
		rs.error = e instanceof Error ? e.message : String(e);
	}
}

/** The lock stock orders behind the day's releases. */
export async function startReleaseOrdersFetch(day: string): Promise<void> {
	rs.error = '';
	try {
		watch(await restockApi.fetchReleaseOrders(day), true);
	} catch (e) {
		rs.error = e instanceof Error ? e.message : String(e);
	}
}

/** Only the Wait Auditing online orders, for the day being looked at. */
export async function startPendingFetch(day: string): Promise<void> {
	rs.error = '';
	try {
		watch(await restockApi.fetchPending(day), true);
	} catch (e) {
		rs.error = e instanceof Error ? e.message : String(e);
	}
}

function watch(job: Job, keepDay = false): void {
	rs.job = job;
	const tick = async () => {
		if (!rs.job) return;
		try {
			const j = await restockApi.job(rs.job.id);
			rs.job = j;
			if (j.status === 'running') {
				setTimeout(tick, 1500);
			} else if (j.status === 'done') {
				rs.meta = await restockApi.meta();
				if (!keepDay) rs.day = null;
				changed();
				setTimeout(() => {
					if (rs.job?.id === j.id) rs.job = null;
				}, 4000);
			}
		} catch {
			setTimeout(tick, 3000);
		}
	};
	setTimeout(tick, 1000);
}

/** A decision's source: a stable value ('系统' / '外部' / '外部修改'), shown in the page's language. */
export function sourceName(source: string): string {
	const en: Record<string, string> = { 系统: 'System', 外部: 'External', 外部修改: 'External (edited)' };
	return t(source, en[source] ?? source);
}

/** "11/06 09:35" in the page's language. */
export function shortStamp(iso: string | null | undefined): string {
	return new Date(iso ?? '').toLocaleString(locale(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

export function fmt(value: number | null | undefined): string {
	if (value === null || value === undefined) return '';
	return value.toLocaleString('en-US', { maximumFractionDigits: 0 });
}
