<script lang="ts">
	import { onMount } from 'svelte';
	import { getSummary, getTrends, getGoalProgress, getProducts } from '$lib/api';
	import type { Summary, TrendPoint, GoalProgress, Product } from '$lib/types';
	import { t, i18n } from '$lib/i18n.svelte';
	import SummaryCards from '../components/SummaryCards.svelte';
	import ProgressGauge from '../components/ProgressGauge.svelte';
	import StockTrendChart from '../components/StockTrendChart.svelte';
	import MoversSection from '../components/MoversSection.svelte';

	let summary = $state<Summary | null>(null);
	let trends: TrendPoint[] = $state([]);
	let progress: GoalProgress | null = $state(null);
	let allProducts: Product[] = $state([]);
	let loading = $state(true);
	let error: string | null = $state(null);
	let segment = $state<'brooklyn' | 'united_scents'>('united_scents');

	let moversProducts = $derived(segment === 'brooklyn' ? allProducts.filter((p) => p.is_brooklyn) : allProducts);

	function formatLastRefreshed(iso: string | null): string {
		if (!iso) return t('never_refreshed');
		const formatted = new Date(iso).toLocaleString(i18n.locale === 'zh' ? 'zh-CN' : 'en-US', {
			dateStyle: 'medium',
			timeStyle: 'short'
		});
		return t('last_refreshed', { time: formatted });
	}

	let refreshStatus = $derived(formatLastRefreshed(summary?.last_refreshed_at ?? null));

	async function fetchData() {
		loading = true;
		error = null;
		try {
			[summary, trends, progress, allProducts] = await Promise.all([
				getSummary(segment),
				getTrends(segment),
				getGoalProgress(segment),
				getProducts(),
			]);
		} catch (e) {
			error = e instanceof Error ? e.message : t('error_load_dashboard');
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		fetchData();
	});

	function switchSegment(seg: 'brooklyn' | 'united_scents') {
		if (seg !== segment) {
			segment = seg;
			fetchData();
		}
	}
</script>

<svelte:head>
	<title>{t('dashboard_title')} — {t('app_subtitle')}</title>
</svelte:head>

<div style="display:flex;align-items:flex-end;justify-content:space-between;gap:var(--space-4);flex-wrap:wrap;margin-bottom:var(--space-4)">
	<div>
		<h1 style="margin-bottom:4px;font-size:28px">{t('dashboard_title')}</h1>
		<p class="text-muted" style="margin:0">{t('dashboard_subtitle')}</p>
		<p class="text-muted" style="margin:4px 0 0;font-size:12px">{t('refresh_schedule')} · {refreshStatus}</p>
	</div>
	<div class="seg" role="radiogroup" aria-label="Segment">
		<label class="seg-opt">
			<input type="radio" name="segment" checked={segment === 'united_scents'} onchange={() => switchSegment('united_scents')} />
			United Scents
		</label>
		<label class="seg-opt">
			<input type="radio" name="segment" checked={segment === 'brooklyn'} onchange={() => switchSegment('brooklyn')} />
			Brooklyn Office
		</label>
	</div>
</div>

{#if loading}
	<div style="display:flex;justify-content:center;padding:80px 0">
		<div class="text-muted">{t('loading_dashboard')}</div>
	</div>
{:else if error}
	<div style="background:rgba(220,60,60,0.08);color:#b91c1c;padding:var(--space-4);border-radius:var(--radius-md)">{error}</div>
{:else if summary && progress}
	<div style="display:flex;flex-direction:column;gap:var(--space-3)">
		<SummaryCards {summary} {segment} />

		<ProgressGauge {progress} />

		<StockTrendChart {trends} />

		<MoversSection products={moversProducts} />
	</div>
{/if}
