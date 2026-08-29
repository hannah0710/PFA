import { describe, expect, it } from 'vitest';
import { changeSinceBaseline, totalValue, formatCurrency, formatPct } from '../src/lib/utils';

const snap = (id: number, us: number, cn: number) => ({
	id, snapshot_date: '2026-08-01', source: 'warehouse_api',
	us_stock: null, us_landing_cost: null, us_stock_value: us,
	china_stock: null, china_fob_cost: null, china_stock_value: cn,
	ethel_current_stock: null, heller_current_stock: null, vernon_current_stock: null,
	ethel_expected_stock: null, heller_expected_stock: null, vernon_expected_stock: null,
	pending_transfer_stock: null, in_production_stock: null, api_last_updated: null,
});

describe('utils', () => {
	it('totalValue sums us + china values', () => {
		expect(totalValue({ latest_snapshot: snap(1, 100, 40) as any })).toBe(140);
	});
	it('changeSinceBaseline is a signed percentage vs baseline', () => {
		const p = { latest_snapshot: snap(2, 80, 0) as any, baseline_snapshot: snap(1, 100, 0) as any };
		expect(changeSinceBaseline(p)).toBeCloseTo(-20);
	});
	it('changeSinceBaseline is null when only one snapshot exists', () => {
		const p = { latest_snapshot: snap(1, 100, 0) as any, baseline_snapshot: snap(1, 100, 0) as any };
		expect(changeSinceBaseline(p)).toBeNull();
	});
	it('formatters', () => {
		expect(formatCurrency(1234.5)).toBe('$1,234.50');
		expect(formatPct(-12.34)).toBe('-12.3%');
	});
});
