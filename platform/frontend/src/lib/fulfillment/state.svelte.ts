// What every fulfillment page shares: the chosen warehouse / window / sort /
// pull, the computed result, and the pull job in progress.

import { ApiError } from '$lib/api/http';
import { locale, onLang } from '$lib/i18n.svelte';
import { api, type Job, type Meta, type Result, type RunInfo, type Sort } from '$lib/api/fulfillment';

const PREFS = 'pfa.fulfillment.prefs';

function readPrefs(): { warehouse?: string; window?: number; sort?: Sort } {
	try {
		return JSON.parse(localStorage.getItem(PREFS) || '{}');
	} catch {
		return {};
	}
}

export function savePrefs(): void {
	try {
		localStorage.setItem(PREFS, JSON.stringify({ warehouse: ff.warehouse, window: ff.window, sort: ff.sort }));
	} catch {
		// private window etc. — the choice just isn't remembered
	}
}

export const ff = $state({
	meta: null as Meta | null,
	warehouse: 'Vernon 2640',
	window: null as number | null,
	sort: null as Sort | null,
	run: null as string | null,
	runs: [] as RunInfo[],
	result: null as Result | null,
	loading: false,
	error: '',
	empty: false,
	job: null as Job | null,
	ready: false
});

// Statuses, notes, warnings and settings help come worded by the backend.
onLang(async () => {
	if (!ff.ready) return;
	try {
		ff.meta = await api.meta();
	} catch {
		// the page keeps the old words until the next load
	}
	load();
});

export async function init(): Promise<void> {
	if (ff.ready) return;
	const prefs = readPrefs();
	try {
		ff.meta = await api.meta();
		if (prefs.warehouse && ff.meta.warehouses.includes(prefs.warehouse)) ff.warehouse = prefs.warehouse;
		else ff.warehouse = ff.meta.warehouses[0] ?? ff.warehouse;
		ff.window = prefs.window ?? null;
		ff.sort = prefs.sort ?? null;
		if (ff.meta.running) watch(ff.meta.running);
	} catch (e) {
		ff.error = e instanceof Error ? e.message : String(e);
	}
	ff.ready = true;
	await load();
}

export async function load(): Promise<void> {
	ff.loading = true;
	ff.error = '';
	try {
		ff.runs = await api.runs(ff.warehouse);
		if (ff.run && !ff.runs.some((r) => r.id === ff.run)) ff.run = null;
		ff.result = await api.result({ run: ff.run, warehouse: ff.warehouse, window: ff.window, sort: ff.sort });
		ff.empty = false;
	} catch (e) {
		ff.result = null;
		if (e instanceof ApiError && e.status === 404) ff.empty = true;
		else ff.error = e instanceof Error ? e.message : String(e);
	} finally {
		ff.loading = false;
	}
}

export async function startFetch(): Promise<void> {
	ff.error = '';
	try {
		watch(await api.fetch(ff.warehouse));
	} catch (e) {
		ff.error = e instanceof Error ? e.message : String(e);
	}
}

function watch(job: Job): void {
	ff.job = job;
	const tick = async () => {
		if (!ff.job) return;
		try {
			const j = await api.job(ff.job.id);
			ff.job = j;
			if (j.status === 'running') {
				setTimeout(tick, 1000);
			} else if (j.status === 'done') {
				ff.run = null; // the new pull is the latest
				await load();
				setTimeout(() => {
					if (ff.job?.id === j.id) ff.job = null;
				}, 4000);
			}
		} catch {
			setTimeout(tick, 2000);
		}
	};
	setTimeout(tick, 800);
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
