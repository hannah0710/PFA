export interface Snapshot {
	id: number;
	snapshot_date: string;
	source: string;
	us_stock: number | null;
	us_landing_cost: number | null;
	us_stock_value: number | null;
	china_stock: number | null;
	china_fob_cost: number | null;
	china_stock_value: number | null;

	ethel_current_stock: number | null;
	heller_current_stock: number | null;
	vernon_current_stock: number | null;
	ethel_expected_stock: number | null;
	heller_expected_stock: number | null;
	vernon_expected_stock: number | null;
	pending_transfer_stock: number | null;
	in_production_stock: number | null;
	api_last_updated: string | null;
}

export interface Product {
	id: number;
	sku: string;
	is_brooklyn: boolean;
	image_filename: string | null;
	latest_snapshot: Snapshot | null;
	previous_snapshot: Snapshot | null;
	baseline_snapshot: Snapshot | null;
}

export interface ProductDetail extends Product {
	snapshots: Snapshot[];
}

export interface SnapshotDate {
	snapshot_date: string;
	count: number;
}

export interface Summary {
	total_skus: number;
	brooklyn_skus: number;
	total_us_stock: number;
	total_us_value: number;
	total_china_stock: number;
	total_china_value: number;
	total_stock: number;
	total_value: number;
	last_refreshed_at: string | null;
}

export interface TrendPoint {
	snapshot_date: string;
	total_us_stock: number;
	total_us_value: number;
	total_china_stock: number;
	total_china_value: number;
}

export interface GoalProgress {
	initial_value: number;
	current_value: number;
	target_value: number;
	deadline: string;
	value_reduction_pct: number;
}

export interface ImportResult {
	status: string;
	snapshot_date: string;
	products_imported: number;
	products_created: number;
	skus_not_found: string[];
}
