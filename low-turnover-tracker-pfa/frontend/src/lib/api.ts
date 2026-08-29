import type { Product, ProductDetail, Snapshot, SnapshotDate, Summary, TrendPoint, GoalProgress, ImportResult } from './types';

// Defaults to '' (same-origin, relative /api/... paths) so production works
// behind an Nginx reverse proxy with no CORS involved. Local dev overrides
// this via frontend/.env (VITE_API_BASE=http://127.0.0.1:8000), since the
// dev server and backend run on different ports.
const BASE = import.meta.env.VITE_API_BASE ?? '';

async function fetchJson<T>(path: string): Promise<T> {
	const res = await fetch(`${BASE}${path}`);
	if (!res.ok) throw new Error(`API error: ${res.status}`);
	return res.json();
}

export async function triggerWarehouseImport(): Promise<ImportResult> {
	const res = await fetch(`${BASE}/api/snapshots/import`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({})
	});
	if (!res.ok) {
		const body = await res.json().catch(() => null);
		throw new Error(body?.detail ?? `API error: ${res.status}`);
	}
	return res.json();
}

export function getProducts(params?: { brooklyn_only?: boolean; search?: string; sort_by?: string }): Promise<Product[]> {
	const sp = new URLSearchParams();
	if (params?.brooklyn_only) sp.set('brooklyn_only', 'true');
	if (params?.search) sp.set('search', params.search);
	if (params?.sort_by) sp.set('sort_by', params.sort_by);
	const qs = sp.toString();
	return fetchJson(`/api/products${qs ? '?' + qs : ''}`);
}

export function getProduct(sku: string): Promise<ProductDetail> {
	return fetchJson(`/api/products/${encodeURIComponent(sku)}`);
}

export function getProductHistory(sku: string): Promise<Snapshot[]> {
	return fetchJson(`/api/products/${encodeURIComponent(sku)}/history`);
}

export function getSnapshotDates(): Promise<SnapshotDate[]> {
	return fetchJson('/api/snapshots');
}

export function getSummary(segment = 'united_scents'): Promise<Summary> {
	return fetchJson(`/api/metrics/summary?segment=${segment}`);
}

export function getTrends(segment = 'united_scents'): Promise<TrendPoint[]> {
	return fetchJson(`/api/metrics/trends?segment=${segment}`);
}

export function getGoalProgress(segment = 'united_scents'): Promise<GoalProgress> {
	return fetchJson(`/api/metrics/goal-progress?segment=${segment}`);
}

export function productImageUrl(sku: string): string {
	return `${BASE}/api/products/${encodeURIComponent(sku)}/image`;
}
