import type { Product } from './types';

export function totalValue(p: Pick<Product, 'latest_snapshot'>): number {
	const s = p.latest_snapshot;
	if (!s) return 0;
	return (s.us_stock_value ?? 0) + (s.china_stock_value ?? 0);
}

export function changeRatio(p: Pick<Product, 'latest_snapshot' | 'previous_snapshot'>): number | null {
	const s = p.latest_snapshot;
	const prev = p.previous_snapshot;
	if (!s || !prev) return null;
	const curr = (s.us_stock_value ?? 0) + (s.china_stock_value ?? 0);
	const old = (prev.us_stock_value ?? 0) + (prev.china_stock_value ?? 0);
	if (old === 0) return null;
	return ((curr - old) / old) * 100;
}

// Change vs. the initial (first warehouse-API) baseline snapshot, not the previous
// one — used by Top/Slow Movers to show overall progress since tracking
// started, matching the Value Reduction Goal gauge's framing. Negative =
// stock value has dropped since baseline (good); positive = grown (bad).
export function changeSinceBaseline(p: Pick<Product, 'latest_snapshot' | 'baseline_snapshot'>): number | null {
	const s = p.latest_snapshot;
	const base = p.baseline_snapshot;
	if (!s || !base || s.id === base.id) return null;
	const curr = (s.us_stock_value ?? 0) + (s.china_stock_value ?? 0);
	const old = (base.us_stock_value ?? 0) + (base.china_stock_value ?? 0);
	if (old === 0) return null;
	return ((curr - old) / old) * 100;
}

export function formatCurrency(value: number | null | undefined): string {
	if (value == null) return '—';
	return new Intl.NumberFormat('en-US', {
		style: 'currency',
		currency: 'USD',
		minimumFractionDigits: 2,
		maximumFractionDigits: 2,
	}).format(value);
}

export function formatNumber(value: number | null | undefined): string {
	if (value == null) return '—';
	return new Intl.NumberFormat('en-US').format(value);
}

export function formatPct(value: number | null | undefined): string {
	if (value == null) return '—';
	return `${value >= 0 ? '+' : ''}${value.toFixed(1)}%`;
}
