<script lang="ts">
	import { onMount } from 'svelte';
	import { getSummary, getTrends, getGoalProgress } from '$lib/api';
	import type { Summary, TrendPoint, GoalProgress } from '$lib/types';
	import SummaryCards from '../components/SummaryCards.svelte';
	import ProgressGauge from '../components/ProgressGauge.svelte';
	import StockTrendChart from '../components/StockTrendChart.svelte';
	import ValueBreakdown from '../components/ValueBreakdown.svelte';

	let summary: Summary | null = $state(null);
	let trends: TrendPoint[] = $state([]);
	let progress: GoalProgress | null = $state(null);
	let loading = $state(true);
	let error: string | null = $state(null);
	let segment: 'brooklyn' | 'united_scents' = $state('united_scents');

	async function fetchData() {
		loading = true;
		error = null;
		try {
			[summary, trends, progress] = await Promise.all([
				getSummary(segment),
				getTrends(segment),
				getGoalProgress(segment),
			]);
		} catch (e) {
			error = e instanceof Error ? e.message : 'Failed to load data';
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
	<title>Dashboard — Low-Turnover Tracker</title>
</svelte:head>

<div style="display:flex;align-items:flex-end;justify-content:space-between;gap:var(--space-4);flex-wrap:wrap;margin-bottom:var(--space-4)">
	<div>
		<h1 style="margin-bottom:4px;font-size:28px">Dashboard</h1>
		<p class="text-muted" style="margin:0">Year-end goal: reduce low-turnover stock value across both segments.</p>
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
		<div class="text-muted">Loading dashboard...</div>
	</div>
{:else if error}
	<div style="background:rgba(220,60,60,0.08);color:#b91c1c;padding:var(--space-4);border-radius:var(--radius-md)">{error}</div>
{:else if summary && progress}
	<div style="display:flex;flex-direction:column;gap:var(--space-3)">
		<SummaryCards {summary} {segment} />

		<ProgressGauge {progress} />

		<div style="display:grid;grid-template-columns:1.4fr 1fr;gap:var(--space-3)">
			<StockTrendChart {trends} />
			<ValueBreakdown {summary} />
		</div>
	</div>
{/if}
