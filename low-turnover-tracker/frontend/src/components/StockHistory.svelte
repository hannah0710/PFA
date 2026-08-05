<script lang="ts">
	import { onMount } from 'svelte';
	import { Chart, LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend } from 'chart.js';
	import type { Snapshot } from '$lib/types';

	Chart.register(LineController, LineElement, PointElement, CategoryScale, LinearScale, Tooltip, Legend);

	let { snapshots, sku }: { snapshots: Snapshot[]; sku: string } = $props();
	let canvas: HTMLCanvasElement;
	let chart: Chart | null = null;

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
						label: 'US Stock',
						data: snapshots.map(s => s.us_stock ?? 0),
						borderColor: accent,
						pointBackgroundColor: accent,
						tension: 0.3,
					},
					{
						label: 'China Stock',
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
	<div class="card-kicker">Stock Value History</div>
	<div style="font-family:var(--font-heading);font-weight:600;font-size:17px;margin-bottom:8px">Stock History — {sku}</div>
	<div style="height:200px">
		<canvas bind:this={canvas}></canvas>
	</div>
	{#if snapshots.length <= 1}
		<p class="text-muted" style="margin-top:8px;text-align:center">Import more snapshots to see history</p>
	{/if}
</div>
