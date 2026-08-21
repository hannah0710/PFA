<script lang="ts">
	import { onMount } from 'svelte';
	import { Chart, LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend } from 'chart.js';
	import type { Snapshot } from '$lib/types';
	import { t, i18n } from '$lib/i18n.svelte';

	Chart.register(LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend);

	let { snapshots, sku }: { snapshots: Snapshot[]; sku: string } = $props();
	let canvas: HTMLCanvasElement;
	let chart: Chart | null = null;

	$effect(() => {
		i18n.locale; // track locale so chart labels update on switch
		if (!chart) return;
		chart.data.datasets[0].label = t('field_us_stock');
		chart.data.datasets[1].label = t('field_china_stock');
		chart.update();
	});

	onMount(() => {
		const textColor = '#201f1d';
		const accent = '#b68235';
		const muted = '#d7d3d3';

		chart = new Chart(canvas, {
			type: 'line',
			data: {
				labels: snapshots.map(s => s.snapshot_date),
				datasets: [
					{
						label: t('field_us_stock'),
						data: snapshots.map(s => s.us_stock ?? 0),
						borderColor: accent,
						pointBackgroundColor: accent,
						tension: 0.3,
					},
					{
						label: t('field_china_stock'),
						data: snapshots.map(s => s.china_stock ?? 0),
						borderColor: muted,
						pointBackgroundColor: muted,
						tension: 0.3,
					}
				]
			},
			options: {
				responsive: true,
				maintainAspectRatio: false,
				plugins: {
					legend: {
						labels: {
							font: { family: "'Lora', serif", size: 12 },
							color: textColor,
						}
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
						},
						grid: { color: 'rgba(32,31,29,0.06)' },
					},
					y: {
						beginAtZero: true,
						ticks: {
							font: { family: "'Lora', serif", size: 10 },
							color: textColor,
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
	<div class="card-kicker">{t('card_stock_value_history')}</div>
	<div style="font-family:var(--font-heading);font-weight:600;font-size:17px;margin-bottom:8px">{t('title_stock_history', { sku })}</div>
	<div style="height:200px">
		<canvas bind:this={canvas}></canvas>
	</div>
	{#if snapshots.length <= 1}
		<p class="text-muted" style="margin-top:8px;text-align:center">{t('empty_history')}</p>
	{/if}
</div>
