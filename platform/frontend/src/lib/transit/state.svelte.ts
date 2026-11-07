// What every transit page shares: the chosen pull and warehouse, the computed
// result, and the pull job in progress.

import { ApiError } from '$lib/api/http';
import { locale, onLang, t } from '$lib/i18n.svelte';
import { api, type Job, type Meta, type Result, type RunInfo } from '$lib/api/transit';

const PREFS = 'pfa.transit.prefs';

function readPrefs(): { warehouse?: string } {
	try {
		return JSON.parse(localStorage.getItem(PREFS) || '{}');
	} catch {
		return {};
	}
}

export function savePrefs(): void {
	try {
		localStorage.setItem(PREFS, JSON.stringify({ warehouse: tr.warehouse }));
	} catch {
		// private window etc. — the choice just isn't remembered
	}
}

export const tr = $state({
	meta: null as Meta | null,
	/** '' = every warehouse */
	warehouse: '',
	run: null as string | null,
	runs: [] as RunInfo[],
	result: null as Result | null,
	loading: false,
	error: '',
	empty: false,
	job: null as Job | null,
	ready: false
});

// Exception texts, group names and settings help come worded by the backend.
onLang(() => {
	if (!tr.ready) return;
	loadMeta();
	load();
});

/** The settings fields and any pull in progress. Retried by load() while
 * missing — e.g. the page was opened before the server was restarted. */
export async function loadMeta(): Promise<boolean> {
	try {
		tr.meta = await api.meta();
		if (tr.meta.running && !tr.job) watch(tr.meta.running);
		return true;
	} catch {
		return false;
	}
}

export async function init(): Promise<void> {
	if (tr.ready) return;
	tr.warehouse = readPrefs().warehouse ?? '';
	tr.ready = true;
	await load();
}

export async function load(): Promise<void> {
	tr.loading = true;
	tr.error = '';
	if (!tr.meta) await loadMeta();
	try {
		tr.runs = await api.runs();
		if (tr.run && !tr.runs.some((r) => r.id === tr.run)) tr.run = null;
		tr.result = await api.result(tr.run);
		if (tr.warehouse && !tr.result.warehouses.includes(tr.warehouse)) tr.warehouse = '';
		tr.empty = false;
	} catch (e) {
		tr.result = null;
		if (e instanceof ApiError && e.status === 404) tr.empty = true;
		else tr.error = e instanceof Error ? e.message : String(e);
	} finally {
		tr.loading = false;
	}
}

export async function startFetch(): Promise<void> {
	tr.error = '';
	try {
		watch(await api.fetch());
	} catch (e) {
		tr.error = e instanceof Error ? e.message : String(e);
	}
}

function watch(job: Job): void {
	tr.job = job;
	const tick = async () => {
		if (!tr.job) return;
		try {
			const j = await api.job(tr.job.id);
			tr.job = j;
			if (j.status === 'running') {
				setTimeout(tick, 1000);
			} else if (j.status === 'done') {
				tr.run = null; // the new pull is the latest
				await load();
				setTimeout(() => {
					if (tr.job?.id === j.id) tr.job = null;
				}, 4000);
			}
		} catch {
			setTimeout(tick, 2000);
		}
	};
	setTimeout(tick, 800);
}

/** What the backend calls a container with no warehouse yet. */
export function unassigned(): string {
	return t('未指定仓', 'No warehouse');
}

/** Does a row belong to the chosen warehouse? */
export function picked(warehouse: string): boolean {
	return !tr.warehouse || tr.warehouse === warehouse;
}

// --- formatting -----------------------------------------------------------------

export function md(iso: string | null | undefined): string {
	return iso ? `${iso.slice(5, 7)}/${iso.slice(8, 10)}` : '—';
}

export function n(value: number | null | undefined, digits = 0): string {
	if (value === null || value === undefined) return '—';
	return value.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function stamp(iso: string | null | undefined): string {
	if (!iso) return '—';
	const d = new Date(iso);
	return d.toLocaleString(locale(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

/** One or two letters, under a day's bar: 一 / Mo. */
export function weekdayShort(iso: string): string {
	return t(weekday(iso).slice(1), weekday(iso).slice(0, 2));
}

export function weekday(iso: string): string {
	const names = t('周日 周一 周二 周三 周四 周五 周六', 'Sun Mon Tue Wed Thu Fri Sat').split(' ');
	return names[new Date(`${iso}T00:00:00`).getDay()];
}

export function daysLeft(d: number | null): string {
	if (d === null) return '—';
	if (d === 0) return t('今天', 'today');
	return d > 0 ? t(`${d} 天`, `${d} d`) : t(`过 ${-d} 天`, `${-d} d over`);
}

export const SEVERITY: Record<string, { label: string; tag: string }> = {
	high: { get label() { return t('高', 'High'); }, tag: 'tag-red' },
	medium: { get label() { return t('中', 'Medium'); }, tag: 'tag-amber' },
	low: { get label() { return t('低', 'Low'); }, tag: 'tag-neutral' }
};

/** Categorical slots validated together (adjacent pairs, on --color-bg); a
 * fifth warehouse and beyond fold into OTHER. */
export const SERIES = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100'];
export const OTHER = '#9a9693';
