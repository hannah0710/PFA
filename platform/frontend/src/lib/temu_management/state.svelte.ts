// What every Temu page shares: the chosen pull, the computed result, and the
// pull job in progress.

import { locale, onLang, t } from '$lib/i18n.svelte';
import { api, type Job, type Listing, type Meta, type PullInfo, type Result, type Status } from '$lib/api/temu_management';

export const tm = $state({
	meta: null as Meta | null,
	pull: null as number | null,
	pulls: [] as PullInfo[],
	result: null as Result | null,
	loading: false,
	error: '',
	job: null as Job | null,
	ready: false
});

onLang(() => {
	if (!tm.ready) return;
	loadMeta();
	load();
});

export async function loadMeta(): Promise<boolean> {
	try {
		tm.meta = await api.meta();
		if (tm.meta.running && !tm.job) watch(tm.meta.running);
		return true;
	} catch {
		return false;
	}
}

export async function init(): Promise<void> {
	if (tm.ready) return;
	tm.ready = true;
	await load();
}

export async function load(): Promise<void> {
	tm.loading = true;
	tm.error = '';
	if (!tm.meta) await loadMeta();
	try {
		tm.pulls = await api.pulls();
		if (tm.pull && !tm.pulls.some((p) => p.id === tm.pull)) tm.pull = null;
		tm.result = await api.result(tm.pull);
	} catch (e) {
		tm.error = e instanceof Error ? e.message : String(e);
	} finally {
		tm.loading = false;
	}
}

/** Copy just the saved fields onto the listing in the result. Only those
 * fields change, so an input the person is still typing in (another field of
 * the same row) is not re-rendered and keeps its text. */
export function applySaved(saved: Listing, fields: (keyof Listing)[]): void {
	const l = tm.result?.listings.find((x) => x.listing_no === saved.listing_no);
	if (!l) return;
	for (const f of fields) (l as unknown as Record<string, unknown>)[f] = saved[f];
	l.updated_at = saved.updated_at;
	const lb = l.weight_lb, oz = l.weight_oz;
	l.weight_total_lb = lb === null && oz === null ? null : (lb ?? 0) + (oz ?? 0) / 16;
}

export async function startFetch(): Promise<void> {
	tm.error = '';
	try {
		watch(await api.fetch());
	} catch (e) {
		tm.error = e instanceof Error ? e.message : String(e);
	}
}

function watch(job: Job): void {
	tm.job = job;
	const tick = async () => {
		if (!tm.job) return;
		try {
			const j = await api.job(tm.job.id);
			tm.job = j;
			if (j.status === 'running') {
				setTimeout(tick, 1000);
			} else if (j.status === 'done') {
				tm.pull = null;
				await load();
				setTimeout(() => {
					if (tm.job?.id === j.id) tm.job = null;
				}, 4000);
			}
		} catch {
			setTimeout(tick, 2000);
		}
	};
	setTimeout(tick, 800);
}

// --- words and formatting ----------------------------------------------------------

export function statusLabel(s: Status): string {
	return {
		purchase: t('需采购', 'Purchase'),
		transfer: t('需调拨', 'Transfer'),
		to_retail: t('批发转电商', 'Wholesale → retail'),
		incoming: t('等在途', 'Wait for incoming'),
		ok: t('够用', 'OK'),
		inactive: t('listing 已下架', 'Listings not live'),
		missing: t('报表无此 SKU', 'Not in report')
	}[s];
}

export function statusTag(s: Status): string {
	return {
		purchase: 'tag-red',
		transfer: 'tag-amber',
		to_retail: 'tag-amber',
		incoming: 'tag-accent',
		ok: 'tag-green',
		inactive: 'tag-neutral',
		missing: 'tag-neutral'
	}[s];
}

export function n(value: number | null | undefined, digits = 0): string {
	if (value === null || value === undefined) return '—';
	return value.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

/** A stock number: blank for zero so the non-zero ones stand out. */
export function q(value: number | null | undefined): string {
	return !value ? '' : n(value);
}

export function stamp(iso: string | null | undefined): string {
	if (!iso) return '—';
	return new Date(iso).toLocaleString(locale(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}
