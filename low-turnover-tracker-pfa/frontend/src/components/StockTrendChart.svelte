<script lang="ts">
	import { onMount } from 'svelte';
	import { Chart, LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend, Filler } from 'chart.js';
	import type { TrendPoint } from '$lib/types';
	import { t, i18n } from '$lib/i18n.svelte';

	Chart.register(LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend, Filler);

	let { trends }: { trends: TrendPoint[] } = $props();
	let canvas: HTMLCanvasElement;
	let chart: Chart | null = null;

	$effect(() => {
		i18n.locale; // track locale so chart labels update on switch
		if (!chart) return;
		chart.data.datasets[0].label = t('card_total_stock_units');
		chart.update();
	});

	onMount(() => {
		const textColor = '#201f1d';
		const accent = '#b68235';

		chart = new Chart(canvas, {
			type: 'line',
			data: {
				labels: trends.map(tp => tp.snapshot_date),
				datasets: [
					{
						label: t('card_total_stock_units'),
						data: trends.map(tp => tp.total_us_stock + tp.total_china_stock),
						borderColor: accent,
						backgroundColor: 'rgba(182,130,53,0.10)',
						tension: 0.3,
						fill: true,
						pointRadius: 3,
						pointBackgroundColor: accent,
					}
				]
			},
			options: {
				responsive: true,
				maintainAspectRatio: false,
				plugins: {
					legend: {
						display: false,
					},
					tooltip: {
						titleFont: { family: "'Lora', serif" },
						bodyFont: { family: "'Lora', serif" },
						callbacks: {
							label: (ctx) => `${ctx.dataset.label}: ${(ctx.parsed.y ?? 0).toLocaleString()}`
						}
					}
				},
				scales: {
					x: {
						ticks: {
							font: { family: "'Lora', serif", size: 10 },
							color: textColor,
							maxRotation: 0,
						},
						grid: { color: 'rgba(32,31,29,0.06)' },
					},
					y: {
						beginAtZero: true,
						ticks: {
							font: { family: "'Lora', serif", size: 10 },
							color: textColor,
							callback: (v) => `${(Number(v) / 1000).toFixed(0)}k`
						},
						grid: { color: 'rgba(32,31,29,0.06)' },
					}
				}
			}
		});

		return () => chart?.destroy();
	});
</script>

<div class="card elev-sm">
	<div class="card-kicker">{t('card_stock_trend')}</div>
	<div style="font-family:var(--font-heading);font-weight:600;font-size:17px;margin-bottom:8px">{t('title_stock_value_over_time')}</div>
	<div style="height:180px">
		<canvas bind:this={canvas}></canvas>
	</div>
	{#if trends.length <= 1}
		<p class="text-muted" style="margin-top:8px;text-align:center">{t('empty_trends')}</p>
	{/if}
</div>
