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
}

export interface Product {
	id: number;
	sku: string;
	is_brooklyn: boolean;
	image_filename: string | null;
	latest_snapshot: Snapshot | null;
	previous_snapshot: Snapshot | null;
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
