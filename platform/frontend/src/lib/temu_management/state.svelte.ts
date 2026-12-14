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
	syncing: false,
	notice: '',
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
	const l = tm.result?.listings.find((x) => x.id === saved.id);
	if (!l) return;
	for (const f of fields) (l as unknown as Record<string, unknown>)[f] = saved[f];
	l.updated_at = saved.updated_at;
	l.spec_dirty = saved.spec_dirty;
	const lb = l.weight_lb, oz = l.weight_oz;
	l.weight_total_lb = lb === null && oz === null ? null : (lb ?? 0) + (oz ?? 0) / 16;
}

/** '2026-12-14T11:20:01-05:00' → '12/14 11:20' */
export function when(iso: string | null | undefined): string {
	return iso ? `${iso.slice(5, 7)}/${iso.slice(8, 10)} ${iso.slice(11, 16)}` : '—';
}

/** Read the Google Sheet only (no my168 login), then reload. */
export async function syncSheet(): Promise<void> {
	tm.error = tm.notice = '';
	tm.syncing = true;
	try {
		const s = await api.sync();
		tm.notice = t(
			`已读取表格：${s.products} 个 SKU，${s.listings} 个 listing（新增 ${s.added}，表格里已删 ${s.removed}）。`,
			`Sheet read: ${s.products} SKUs, ${s.listings} listings (${s.added} new, ${s.removed} gone from the sheet).`
		);
		await load();
	} catch (e) {
		tm.error = e instanceof Error ? e.message : String(e);
	} finally {
		tm.syncing = false;
	}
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
		ok: t('够用', 'OK'),
		inactive: t('listing 已下架', 'Listings not live'),
		missing: t('my168 无库存记录', 'No stock on my168')
	}[s];
}

export function statusTag(s: Status): string {
	return {
		purchase: 'tag-red',
		transfer: 'tag-amber',
		to_retail: 'tag-amber',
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
