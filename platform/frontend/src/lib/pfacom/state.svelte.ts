// What every PFA.com page shares: the chosen pull and date range, the
// computed result, and the pull job in progress.

import { ApiError } from '$lib/api/http';
import { locale, onLang, t } from '$lib/i18n.svelte';
import { api, type Channel, type Job, type Meta, type Result, type RunInfo } from '$lib/api/pfacom';

const PREFS = 'pfa.pfacom.prefs';

/** Range presets; 'custom' uses start / end as typed. */
export type Preset = 'launch' | '30' | '7' | 'month' | 'custom';

function readPrefs(): { preset?: Preset } {
	try {
		return JSON.parse(localStorage.getItem(PREFS) || '{}');
	} catch {
		return {};
	}
}

export function savePrefs(): void {
	try {
		localStorage.setItem(PREFS, JSON.stringify({ preset: pc.preset }));
	} catch {
		// private window etc. — the choice just isn't remembered
	}
}

export const pc = $state({
	meta: null as Meta | null,
	preset: 'launch' as Preset,
	start: '' as string,
	end: '' as string,
	run: null as string | null,
	runs: [] as RunInfo[],
	result: null as Result | null,
	loading: false,
	error: '',
	empty: false,
	job: null as Job | null,
	ready: false
});

// The labels, warnings and settings help come worded by the backend.
onLang(() => {
	if (!pc.ready) return;
	loadMeta();
	load();
});

export async function loadMeta(): Promise<boolean> {
	try {
		pc.meta = await api.meta();
		if (pc.meta.running && !pc.job) watch(pc.meta.running);
		return true;
	} catch {
		return false;
	}
}

export async function init(): Promise<void> {
	if (pc.ready) return;
	pc.preset = readPrefs().preset ?? 'launch';
	if (pc.preset === 'custom') pc.preset = 'launch';
	pc.ready = true;
	await load();
}

function iso(d: Date): string {
	return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** start / end for a preset, counted back from the pull's own day. */
function presetRange(preset: Preset, asOf: string): { start: string | null; end: string | null } {
	if (preset === 'launch') return { start: null, end: null }; // the server's default
	if (preset === 'custom') return { start: pc.start || null, end: pc.end || null };
	const end = new Date(`${asOf}T00:00:00`);
	const start = new Date(end);
	if (preset === 'month') start.setDate(1);
	else start.setDate(end.getDate() - Number(preset) + 1);
	return { start: iso(start), end: iso(end) };
}

export function rangeQuery() {
	const r = pc.result ? presetRange(pc.preset, pc.result.run.as_of) : { start: null, end: null };
	return { run: pc.run, ...r };
}

export async function load(): Promise<void> {
	pc.loading = true;
	pc.error = '';
	if (!pc.meta) await loadMeta();
	try {
		pc.runs = await api.runs();
		if (pc.run && !pc.runs.some((r) => r.id === pc.run)) pc.run = null;
		// The presets count back from the pull's day, so the first load of a
		// pull (no result yet) uses the default range, then re-asks.
		const first = !pc.result;
		pc.result = await api.result(rangeQuery());
		if (first && pc.preset !== 'launch') pc.result = await api.result(rangeQuery());
		pc.start = pc.result.range.start;
		pc.end = pc.result.range.end;
		pc.empty = false;
	} catch (e) {
		pc.result = null;
		if (e instanceof ApiError && e.status === 404) pc.empty = true;
		else pc.error = e instanceof Error ? e.message : String(e);
	} finally {
		pc.loading = false;
	}
}

export async function choose(preset: Preset): Promise<void> {
	pc.preset = preset;
	savePrefs();
	await load();
}

export async function startFetch(): Promise<void> {
	pc.error = '';
	try {
		watch(await api.fetch());
	} catch (e) {
		pc.error = e instanceof Error ? e.message : String(e);
	}
}

function watch(job: Job): void {
	pc.job = job;
	const tick = async () => {
		if (!pc.job) return;
		try {
			const j = await api.job(pc.job.id);
			pc.job = j;
			if (j.status === 'running') {
				setTimeout(tick, 1000);
			} else if (j.status === 'done') {
				pc.run = null; // the new pull is the latest
				await load();
				setTimeout(() => {
					if (pc.job?.id === j.id) pc.job = null;
				}, 4000);
			}
		} catch {
			setTimeout(tick, 2000);
		}
	};
	setTimeout(tick, 800);
}

// --- formatting -----------------------------------------------------------------

export function n(value: number | null | undefined, digits = 0): string {
	if (value === null || value === undefined) return '—';
	return value.toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function pct(value: number | null | undefined, digits = 0): string {
	if (value === null || value === undefined) return '—';
	return `${(value * 100).toFixed(digits)}%`;
}

export function money(value: number | null | undefined): string {
	if (value === null || value === undefined) return '—';
	return `$${value.toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
}

export function days(value: number | null | undefined): string {
	if (value === null || value === undefined) return '—';
	const v = value < 10 ? value.toFixed(1) : value.toFixed(0);
	return t(`${v} 天`, `${v} d`);
}

export function md(iso: string | null | undefined): string {
	return iso ? `${iso.slice(5, 7)}/${iso.slice(8, 10)}` : '—';
}

/** "2026-11-05T13:36" → "11/05 13:36" */
export function when(iso: string | null | undefined): string {
	return iso ? `${md(iso)} ${iso.slice(11, 16)}` : '—';
}

export function stamp(iso: string | null | undefined): string {
	if (!iso) return '—';
	return new Date(iso).toLocaleString(locale(), { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

export function weekday(iso: string): string {
	const names = t('周日 周一 周二 周三 周四 周五 周六', 'Sun Mon Tue Wed Thu Fri Sat').split(' ');
	return names[new Date(`${iso}T00:00:00`).getDay()];
}

/** One or two letters, under a day's bar: 一 / Mo. */
export function weekdayShort(iso: string): string {
	return t(weekday(iso).slice(1), weekday(iso).slice(0, 2));
}

/** Saturday or Sunday. */
export function weekend(iso: string): boolean {
	return [0, 6].includes(new Date(`${iso}T00:00:00`).getDay());
}

export const CHANNELS: Channel[] = ['self', 'quote', 'staff'];

/** Fixed per channel, never by rank (the platform's validated categorical
 * slots, same order as the transit warehouses). */
export const COLOR: Record<Channel, string> = { self: '#2a78d6', quote: '#eb6834', staff: '#1baf7a' };

export const OUTCOME_TAG: Record<string, string> = { completed: 'tag-green', canceled: 'tag-neutral', open: 'tag-amber' };
