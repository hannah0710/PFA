// What the 发货 → my168 and my168 商品 pages share: meta (login, warehouses)
// and the background job they start (one my168 job runs at a time).

import { onLang } from '$lib/i18n.svelte';
import { api, type Job, type ShipMeta } from '$lib/api/temu_shipping';

export const ship = $state({
	meta: null as ShipMeta | null,
	job: null as Job | null,
	error: ''
});

const listeners = new Set<(job: Job) => void>();

/** Called when a job finishes (done or failed), to reload what it changed. */
export function onJobEnd(fn: (job: Job) => void): () => void {
	listeners.add(fn);
	return () => listeners.delete(fn);
}

onLang(() => {
	if (ship.meta) loadMeta();
});

export async function loadMeta(): Promise<void> {
	try {
		ship.meta = await api.meta();
		if (ship.meta.running && !ship.job) watch(ship.meta.running);
	} catch (e) {
		ship.error = e instanceof Error ? e.message : String(e);
	}
}

export async function run(start: () => Promise<Job>): Promise<void> {
	ship.error = '';
	try {
		watch(await start());
	} catch (e) {
		ship.error = e instanceof Error ? e.message : String(e);
	}
}

export function watch(job: Job): void {
	ship.job = job;
	const tick = async () => {
		if (!ship.job) return;
		try {
			const j = await api.job(ship.job.id);
			ship.job = j;
			if (j.status === 'running') {
				setTimeout(tick, 1000);
				return;
			}
			for (const fn of listeners) fn(j);
			loadMeta();
			if (j.status === 'done')
				setTimeout(() => {
					if (ship.job?.id === j.id) ship.job = null;
				}, 4000);
		} catch {
			setTimeout(tick, 2000);
		}
	};
	setTimeout(tick, 800);
}

export const busy = () => ship.job?.status === 'running';

export function fmt(v: number | null | undefined, digits = 1): string {
	if (!v) return '—';
	return v.toLocaleString('en-US', { maximumFractionDigits: digits });
}
