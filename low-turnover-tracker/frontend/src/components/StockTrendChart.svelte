<script lang="ts">
	import { onMount } from 'svelte';
	import { Chart, LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend, Filler } from 'chart.js';
	import type { TrendPoint } from '$lib/types';

	Chart.register(LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend, Filler);

	let { trends }: { trends: TrendPoint[] } = $props();
	let canvas: HTMLCanvasElement;
	let chart: Chart | null = null;

	onMount(() => {
		const textColor = '#201f1d';
		const accent = '#b68235';
		const muted = '#d7d3d3';

		chart = new Chart(canvas, {
			type: 'line',
			data: {
				labels: trends.map(t => t.snapshot_date),
				datasets: [
					{
						label: 'US Stock',
						data: trends.map(t => t.total_us_stock),
						borderColor: accent,
						backgroundColor: 'rgba(182,130,53,0.10)',
						tension: 0.3,
						fill: true,
						pointRadius: 3,
						pointBackgroundColor: accent,
					},
					{
						label: 'China Stock',
						data: trends.map(t => t.total_china_stock),
						borderColor: muted,
						backgroundColor: 'rgba(215,211,211,0.15)',
						tension: 0.3,
						fill: true,
						pointRadius: 3,
						pointBackgroundColor: muted,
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
	<div class="card-kicker">Stock Trend</div>
	<div style="font-family:var(--font-heading);font-weight:600;font-size:17px;margin-bottom:8px">Stock value over time</div>
	<div style="height:180px">
		<canvas bind:this={canvas}></canvas>
	</div>
	{#if trends.length <= 1}
		<p class="text-muted" style="margin-top:8px;text-align:center">Import more snapshots to see trends</p>
	{/if}
</div>
