import { browser } from '$app/environment';

export type Locale = 'en' | 'zh';

const STORAGE_KEY = 'locale';

const translations = {
	en: {
		app_subtitle: 'Low-Turnover Tracker',
		nav_dashboard: 'Dashboard',
		nav_products: 'Products',

		dashboard_title: 'Dashboard',
		dashboard_subtitle: 'Year-end goal: reduce low-turnover stock value.',
		refresh_schedule: 'Refreshes daily at 8:00 AM Pacific Time',
		last_refreshed: 'Last refreshed {time}',
		never_refreshed: 'not yet refreshed',
		loading_dashboard: 'Loading dashboard...',
		error_load_dashboard: 'Failed to load data',

		products_title: 'Products',
		products_count: '{filtered} of {total} SKUs',
		search_placeholder: 'Search SKU...',
		loading_products: 'Loading products...',
		error_load_products: 'Failed to load products',

		back_to_products: '← Back to products',
		loading_product: 'Loading product...',
		error_product_not_found: 'Product not found',
		card_latest_stock: 'Latest Stock Data',
		field_snapshot_date: 'Snapshot Date',
		field_total_value: 'Total Value',
		no_snapshot_data: 'No snapshot data available',

		field_us_stock: 'US Stock',
		field_us_landing_cost: 'US Landing Cost',
		label_us_stock_value: 'US Stock Value',
		field_china_stock: 'Origin Stock',
		field_china_fob_cost: 'Origin FOB Cost',
		label_china_stock_value: 'Origin Stock Value',

		skus_tracked_count: '{n} SKUs tracked',
		card_total_skus: 'Total SKUs',
		card_total_stock_units: 'Total Stock Units',
		card_total_stock_value: 'Total Stock Value',
		us_origin_line: 'US {us} · Origin {origin}',

		card_value_reduction_goal: 'Value Reduction Goal',
		progress_toward: 'Progress toward {target}',
		label_current: 'Current: {value}',
		label_target: 'Target: {value}',
		label_started_at: 'Started at: {value}',
		label_deadline: 'Deadline: by {date} · ',
		status_on_track: 'On track',
		status_behind_pace: 'Behind pace',
		goal_not_configured: 'Goal target not set yet.',

		card_stock_trend: 'Stock Trend',
		title_stock_value_over_time: 'Stock value over time',
		empty_trends: 'Import more snapshots to see trends',

		card_stock_value_history: 'Stock Value History',
		title_stock_history: 'Stock History — {sku}',
		empty_history: 'Import more snapshots to see history',

		col_img: 'Img',
		col_sku: 'SKU',
		col_us_value: 'US Value',
		col_cn_stock: 'Origin Stock',
		col_cn_value: 'Origin Value',
		col_change: 'Change',
		col_origin: 'Origin',

		movers_section_title: 'Top Movers & Slow Movers',
		top_movers_title: 'Top Movers',
		top_movers_subtitle: 'Biggest drop in value since the initial baseline',
		slow_movers_title: 'Slow Movers',
		slow_movers_subtitle: 'Stalled or grew in value since the initial baseline',
		movers_no_data: 'Not enough snapshot history yet',
	},
	zh: {
		app_subtitle: '低动销库存追踪',
		nav_dashboard: '仪表盘',
		nav_products: '产品',

		dashboard_title: '仪表盘',
		dashboard_subtitle: '年度目标：降低低动销库存价值。',
		refresh_schedule: '每日太平洋时间上午8点自动刷新',
		last_refreshed: '上次刷新：{time}',
		never_refreshed: '尚未刷新过',
		loading_dashboard: '正在加载仪表盘…',
		error_load_dashboard: '数据加载失败',

		products_title: '产品',
		products_count: '{total} 个中的 {filtered} 个 SKU',
		search_placeholder: '搜索 SKU…',
		loading_products: '正在加载产品…',
		error_load_products: '产品加载失败',

		back_to_products: '← 返回产品列表',
		loading_product: '正在加载产品…',
		error_product_not_found: '未找到该产品',
		card_latest_stock: '最新库存数据',
		field_snapshot_date: '快照日期',
		field_total_value: '总价值',
		no_snapshot_data: '暂无快照数据',

		field_us_stock: '美国库存',
		field_us_landing_cost: '美国到岸成本',
		label_us_stock_value: '美国库存价值',
		field_china_stock: '产地库存',
		field_china_fob_cost: '产地离岸成本',
		label_china_stock_value: '产地库存价值',

		skus_tracked_count: '追踪 {n} 个 SKU',
		card_total_skus: 'SKU 总数',
		card_total_stock_units: '库存总数量',
		card_total_stock_value: '库存总价值',
		us_origin_line: '美国 {us} · 产地 {origin}',

		card_value_reduction_goal: '价值削减目标',
		progress_toward: '距目标 {target} 的进度',
		label_current: '当前：{value}',
		label_target: '目标：{value}',
		label_started_at: '起始值：{value}',
		label_deadline: '截止日期：{date} · ',
		status_on_track: '进度正常',
		status_behind_pace: '进度落后',
		goal_not_configured: '尚未设置目标值。',

		card_stock_trend: '库存趋势',
		title_stock_value_over_time: '库存价值变化趋势',
		empty_trends: '导入更多快照以查看趋势',

		card_stock_value_history: '库存价值历史',
		title_stock_history: '库存历史 — {sku}',
		empty_history: '导入更多快照以查看历史记录',

		col_img: '图片',
		col_sku: 'SKU',
		col_us_value: '美国价值',
		col_cn_stock: '产地库存',
		col_cn_value: '产地价值',
		col_change: '变化',
		col_origin: '原产地',

		movers_section_title: '库存变化排行',
		top_movers_title: '去化榜',
		top_movers_subtitle: '自初始基线以来价值降幅最大',
		slow_movers_title: '滞销榜',
		slow_movers_subtitle: '自初始基线以来停滞不前或有所增长',
		movers_no_data: '暂无足够的快照历史数据',
	},
} as const;

export type TranslationKey = keyof typeof translations.en;

function loadInitialLocale(): Locale {
	if (browser) {
		const saved = localStorage.getItem(STORAGE_KEY);
		if (saved === 'en' || saved === 'zh') return saved;
	}
	return 'en';
}

class I18nState {
	locale: Locale = $state(loadInitialLocale());

	set(locale: Locale) {
		this.locale = locale;
		if (browser) localStorage.setItem(STORAGE_KEY, locale);
	}
}

export const i18n = new I18nState();

export function t(key: TranslationKey, params?: Record<string, string | number>): string {
	let str: string = translations[i18n.locale][key] ?? translations.en[key] ?? key;
	if (params) {
		for (const [k, v] of Object.entries(params)) {
			str = str.replaceAll(`{${k}}`, String(v));
		}
	}
	return str;
}

// origin_country is stored raw from the source xlsx as a Simplified-Chinese
// country name (and "0" where the cell was blank). Show English names in the
// `en` locale, the original in `zh`, and "—" for missing.
const ORIGIN_EN: Record<string, string> = {
	中国: 'China',
	美国: 'USA',
	土耳其: 'Turkey',
	印度: 'India',
	加拿大: 'Canada',
	越南: 'Vietnam',
	加纳: 'Ghana',
	波兰: 'Poland',
	柬埔寨: 'Cambodia',
	德国: 'Germany',
	以色列: 'Israel',
	西班牙: 'Spain',
	巴西: 'Brazil',
	哥伦比亚: 'Colombia',
	匈牙利: 'Hungary',
	中国台湾: 'Taiwan'
};

export function originLabel(origin: string | null | undefined): string {
	if (!origin || origin === '0') return '—';
	if (i18n.locale === 'en') return ORIGIN_EN[origin] ?? origin;
	return origin;
}
