<script lang="ts">
	// Stacked bars on one axis, a hover tooltip per bar. Segments are drawn
	// bottom-up in `order`; colour follows the segment's key, never its rank.
	import type { Snippet } from 'svelte';

	interface Bar {
		label: string;
		sub?: string;
		parts: Record<string, number>;
		/** draw the label in bold (e.g. a weekend, today) */
		strong?: boolean;
	}

	let {
		bars,
		order,
		colors,
		tip,
		height = 220,
		ariaLabel
	}: {
		bars: Bar[];
		order: string[];
		colors: Record<string, string>;
		tip: Snippet<[number]>;
		height?: number;
		ariaLabel: string;
	} = $props();

	const W = 760;
	const PAD = { top: 22, right: 8, bottom: 40, left: 32 };
	let H = $derived(height);
	let totals = $derived(bars.map((b) => order.reduce((a, k) => a + (b.parts[k] ?? 0), 0)));
	let max = $derived(Math.max(4, ...totals));
	let step = $derived((W - PAD.left - PAD.right) / Math.max(1, bars.length));
	let barW = $derived(Math.max(3, Math.min(30, step * 0.62)));
	// Label every k-th bar so the axis never crowds.
	let every = $derived(Math.max(1, Math.ceil(bars.length / 16)));
	const y = (v: number) => H - PAD.bottom - (v / max) * (H - PAD.top - PAD.bottom);
	let ticks = $derived(Array.from(new Set([0, Math.round(max / 2), max])));
	let hover = $state<number | null>(null);

	type Seg = { key: string; from: number; to: number; top: boolean };
	function segments(b: Bar): Seg[] {
		const keys = order.filter((k) => (b.parts[k] ?? 0) > 0);
		let from = 0;
		return keys.map((k, i) => {
			const seg = { key: k, from, to: from + b.parts[k], top: i === keys.length - 1 };
			from = seg.to;
			return seg;
		});
	}

	/** One stacked fill: 2px surface gap to the one below, 4px rounded top end. */
	function segment(cx: number, seg: Seg): string {
		const x0 = cx - barW / 2;
		const x1 = cx + barW / 2;
		const yb = y(seg.from) - (seg.from ? 1 : 0);
		const yt = y(seg.to) + (seg.top ? 0 : 1);
		const rr = seg.top ? Math.min(4, barW / 2, (yb - yt) / 2) : 0;
		return `M${x0},${yb} L${x0},${yt + rr} Q${x0},${yt} ${x0 + rr},${yt} L${x1 - rr},${yt} Q${x1},${yt} ${x1},${yt + rr} L${x1},${yb} Z`;
	}
</script>

<div class="chart" role="img" aria-label={ariaLabel}>
	<svg viewBox="0 0 {W} {H}" width="100%" preserveAspectRatio="xMidYMid meet">
		{#each ticks as t}
			<line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} class="grid" />
			<text x={PAD.left - 6} y={y(t) + 4} text-anchor="end" class="axis">{t}</text>
		{/each}
		{#each bars as b, i}
			{@const cx = PAD.left + step * i + step / 2}
			<rect
				x={cx - step / 2} y={PAD.top} width={step} height={H - PAD.top - PAD.bottom} fill="transparent"
				role="presentation" onmouseenter={() => (hover = i)} onmouseleave={() => (hover = null)}
			/>
			{#if hover === i}<rect x={cx - step / 2} y={PAD.top} width={step} height={H - PAD.top - PAD.bottom} class="hover" pointer-events="none" />{/if}
			{#each segments(b) as seg}
				<path pointer-events="none" fill={colors[seg.key]} d={segment(cx, seg)} />
			{/each}
			{#if totals[i] && (bars.length <= 31 || hover === i)}
				<text x={cx} y={y(totals[i]) - 5} text-anchor="middle" class="value">{totals[i]}</text>
			{/if}
			{#if i % every === 0}
				<text x={cx} y={H - PAD.bottom + 15} text-anchor="middle" class="axis" class:bold={b.strong}>{b.label}</text>
				{#if b.sub}<text x={cx} y={H - PAD.bottom + 29} text-anchor="middle" class="axis">{b.sub}</text>{/if}
			{/if}
		{/each}
	</svg>
	{#if hover !== null}
		<div class="tip small" style="left:{Math.min(88, Math.max(12, ((PAD.left + step * hover + step / 2) / W) * 100))}%">
			{@render tip(hover)}
		</div>
	{/if}
</div>

<style>
	.chart {
		position: relative;
	}
	.chart svg {
		display: block;
		overflow: visible;
	}
	.grid {
		stroke: var(--color-divider);
		stroke-width: 1;
	}
	.axis {
		font-size: 11px;
		fill: var(--color-neutral-700);
	}
	.axis.bold {
		font-weight: 600;
		fill: var(--color-text);
	}
	.value {
		font-size: 11px;
		fill: var(--color-text);
	}
	.hover {
		fill: var(--color-accent-100);
	}
	.tip {
		position: absolute;
		top: 0;
		transform: translateX(-50%);
		background: var(--color-neutral-100);
		border: 1px solid var(--color-divider);
		border-radius: 6px;
		padding: 6px 10px;
		pointer-events: none;
		white-space: nowrap;
		display: flex;
		flex-direction: column;
		gap: 2px;
		box-shadow: var(--shadow-sm);
		z-index: 2;
	}
	.tip :global(div) {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.tip :global(i) {
		width: 10px;
		height: 10px;
		border-radius: 2px;
		display: inline-block;
	}
</style>
