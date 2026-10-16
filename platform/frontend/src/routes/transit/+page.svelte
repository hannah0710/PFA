<script lang="ts">
	import { tr, picked, md, n, weekday, SERIES, OTHER, SEVERITY } from '$lib/transit/state.svelte';

	const DAYS = 14;

	let r = $derived(tr.result!);
	let s = $derived(r.summary);
	let cal = $derived(r.calendar.filter((c) => picked(c.warehouse)));
	// Colour follows the warehouse, not the filter: fixed by its place among all.
	let color = $derived(
		Object.fromEntries(r.calendar.map((c, i) => [c.warehouse, SERIES[i] ?? OTHER])) as Record<string, string>
	);
	let rows = $derived(r.containers.filter((c) => picked(c.warehouse) && !c.stale && !c.parcel));
	let counts = $derived({
		on_water: rows.filter((c) => c.on_water).length,
		receiving: rows.filter((c) => c.receiving).length,
		soon: rows.filter((c) => c.on_water && c.days_left !== null && c.days_left < 7).length,
		pieces: rows.filter((c) => c.on_water).reduce((a, c) => a + c.pieces, 0)
	});
	let issues = $derived(r.issues.filter((i) => picked(i.warehouse || '未指定仓')));
	let top = $derived(issues.filter((i) => i.severity === 'high').slice(0, 6));

	// --- chart: containers due per day, stacked by warehouse; tick = capacity ---
	type Bar = {
		day: string;
		parts: { warehouse: string; count: number }[];
		total: number;
		capacity: number;
		backlog: number;
		level: string;
	};
	let bars = $derived<Bar[]>(
		Array.from({ length: Math.min(DAYS, cal[0]?.days.length ?? 0) }, (_, i) => {
			const parts = cal.map((c) => ({ warehouse: c.warehouse, count: c.days[i].arriving.length }));
			const levels = cal.map((c) => c.days[i].level);
			return {
				day: cal[0].days[i].day,
				parts,
				total: parts.reduce((a, p) => a + p.count, 0),
				capacity: cal.reduce((a, c) => a + c.days[i].capacity, 0),
				backlog: cal.reduce((a, c) => a + c.days[i].backlog, 0),
				level: levels.includes('over') ? 'over' : levels.includes('busy') ? 'busy' : 'ok'
			};
		})
	);
	let pressure = $derived(bars.filter((b) => b.level !== 'ok').length);

	const W = 760;
	const H = 220;
	const PAD = { top: 22, right: 8, bottom: 40, left: 28 };
	let max = $derived(Math.max(4, ...bars.map((b) => Math.max(b.total, b.capacity))));
	let step = $derived((W - PAD.left - PAD.right) / Math.max(1, bars.length));
	let barW = $derived(Math.min(30, step * 0.6));
	const y = (v: number) => H - PAD.bottom - (v / max) * (H - PAD.top - PAD.bottom);
	let ticks = $derived(Array.from(new Set([0, Math.round(max / 2), max])));

	let hover = $state<number | null>(null);

	type Seg = { warehouse: string; from: number; to: number; top: boolean };
	function segments(b: Bar): Seg[] {
		const parts = b.parts.filter((p) => p.count);
		let from = 0;
		return parts.map((p, k) => {
			const seg = { warehouse: p.warehouse, from, to: from + p.count, top: k === parts.length - 1 };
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
		const rr = seg.top ? Math.min(4, (yb - yt) / 2) : 0;
		return `M${x0},${yb} L${x0},${yt + rr} Q${x0},${yt} ${x0 + rr},${yt} L${x1 - rr},${yt} Q${x1},${yt} ${x1},${yt + rr} L${x1},${yb} Z`;
	}
</script>

<svelte:head>
	<title>总览 — 海运在途</title>
</svelte:head>

<div class="grid-cards">
	<a class="card elev-sm" href="/transit/containers">
		<div class="card-kicker">海上</div>
		<div class="card-title">{counts.on_water}</div>
		<p class="card-body">个柜 · {n(counts.pieces)} 件{#if counts.receiving} · 收货中 {counts.receiving}{/if}</p>
	</a>
	<a class="card elev-sm" href="/transit/calendar">
		<div class="card-kicker">7 天内到仓</div>
		<div class="card-title">{counts.soon}</div>
		<p class="card-body">个柜（含 ETA 已过、还没收货的）</p>
	</a>
	<a class="card elev-sm" href="/transit/calendar">
		<div class="card-kicker">卸柜压力</div>
		<div class="card-title" class:red={pressure > 0}>{pressure}</div>
		<p class="card-body">未来 {DAYS} 天里卸不完、要顺延的天数</p>
	</a>
	<a class="card elev-sm" href="/transit/exceptions">
		<div class="card-kicker">异常</div>
		<div class="card-title" class:red={issues.some((i) => i.severity === 'high')}>{issues.length}</div>
		<p class="card-body">
			{#each Object.entries(r.groups) as [g, label], i}{i ? ' · ' : ''}{label} {issues.filter((x) => x.group === g).length}{/each}
		</p>
	</a>
</div>

{#if r.moves.length}
	<div class="banner" style="margin-top:var(--space-4)">
		最近有 {r.moves.length} 次改了目标仓{#if r.moves.some((m) => m.orders.some((o) => o.side === 'from'))}，其中有原仓订单锁在柜上{/if}。
		<a href="/transit/moves">看调仓 →</a>
	</div>
{/if}

<div class="section">
	<h2>未来 {DAYS} 天每天到几个柜</h2>
	{#if bars.length}
		<div class="chart-legend small">
			{#each cal as c}
				<span><i style="background:{color[c.warehouse]}"></i>{c.warehouse}</span>
			{/each}
			<span><i class="cap"></i>当天能卸</span>
		</div>
		<div class="chart" role="img" aria-label="未来 {DAYS} 天每天到柜数，按仓分色；横线是当天能卸的柜数">
			<svg viewBox="0 0 {W} {H}" width="100%" preserveAspectRatio="xMidYMid meet">
				{#each ticks as t}
					<line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} class="grid" />
					<text x={PAD.left - 6} y={y(t) + 4} text-anchor="end" class="axis">{t}</text>
				{/each}
				{#each bars as b, i}
					{@const cx = PAD.left + step * i + step / 2}
					<!-- hit target wider than the bar -->
					<rect
						x={cx - step / 2} y={PAD.top} width={step} height={H - PAD.top - PAD.bottom} fill="transparent"
						role="presentation" onmouseenter={() => (hover = i)} onmouseleave={() => (hover = null)}
					/>
					{#if hover === i}<rect x={cx - step / 2} y={PAD.top} width={step} height={H - PAD.top - PAD.bottom} class="hover" pointer-events="none" />{/if}
					{#each segments(b) as seg}
						<path pointer-events="none" fill={color[seg.warehouse]} d={segment(cx, seg)} />
					{/each}
					<line x1={cx - barW / 2 - 4} x2={cx + barW / 2 + 4} y1={y(b.capacity)} y2={y(b.capacity)} class="cap" pointer-events="none" />
					{#if b.total}<text x={cx} y={y(b.total) - 5} text-anchor="middle" class="value">{b.total}</text>{/if}
					<text x={cx} y={H - PAD.bottom + 15} text-anchor="middle" class="axis" class:bold={b.level !== 'ok'}>{md(b.day)}</text>
					<text x={cx} y={H - PAD.bottom + 29} text-anchor="middle" class="axis">{weekday(b.day).slice(1)}</text>
					{#if b.level !== 'ok'}<circle cx={cx} cy={H - 4} r="3" class={b.level} pointer-events="none" />{/if}
				{/each}
			</svg>
			{#if hover !== null}
				{@const b = bars[hover]}
				<div class="tip small" style="left:{((PAD.left + step * hover + step / 2) / W) * 100}%">
					<strong>{md(b.day)} {weekday(b.day)}</strong>
					{#each b.parts as p}<div><i style="background:{color[p.warehouse]}"></i>{p.warehouse} 到 {p.count}</div>{/each}
					<div class="text-muted">能卸 {b.capacity}{b.backlog ? ` · 当天卸不完 ${b.backlog}` : ''}</div>
				</div>
			{/if}
		</div>
		<p class="text-muted small" style="margin-top:var(--space-2)">
			到柜日 = ETA + 设置里的偏移天数；ETA 已过还没收货的柜算在今天。底部圆点：<span class="tag tag-amber">黄</span> 有柜要顺延到下一天，<span class="tag tag-red">红</span> 积压超过一天的量。
			<a href="/transit/calendar">按仓看明细 →</a>
		</p>
	{:else}
		<p class="text-muted">所选仓库未来没有预计到柜。</p>
	{/if}
</div>

<div class="section">
	<h2>各仓</h2>
	<div class="table-card table-wrap">
		<table class="table">
			<thead><tr><th>仓库</th><th class="num">海上</th><th class="num">7 天内到</th><th class="num">收货中</th><th class="num">异常</th></tr></thead>
			<tbody>
				{#each s.by_warehouse.filter((w) => picked(w.warehouse)) as w}
					<tr>
						<td>{w.warehouse}</td>
						<td class="num">{w.on_water}</td>
						<td class="num">{w.arriving_soon}</td>
						<td class="num">{w.receiving}</td>
						<td class="num">{r.issues.filter((i) => (i.warehouse || '未指定仓') === w.warehouse).length}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	<p class="text-muted small">
		只算整柜。{#if s.parcels}没有柜号的空运 / 快递 {s.parcels} 票不计入，<a href="/transit/containers?show=parcel">单独看</a>。{/if}
		{#if s.stale}ETA 早于设置的陈旧天数仍未收货的 {s.stale} 个运输单也不计入，见 <a href="/transit/exceptions">异常</a>。{/if}
	</p>
</div>

{#if top.length}
	<div class="section">
		<h2>先看这几条</h2>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>严重度</th><th>柜</th><th>仓库</th><th>问题</th><th>说明</th></tr></thead>
				<tbody>
					{#each top as i}
						<tr>
							<td><span class="tag {SEVERITY[i.severity].tag}">{SEVERITY[i.severity].label}</span></td>
							<td class="nowrap"><a class="so" href="/transit/containers?q={encodeURIComponent(i.key)}">{i.key}</a></td>
							<td>{i.warehouse || '未指定仓'}</td>
							<td>{i.title}</td>
							<td class="small clamp">{i.detail}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<p class="text-muted small"><a href="/transit/exceptions">全部异常 →</a></p>
	</div>
{/if}

<style>
	.clamp {
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
		max-width: 420px;
	}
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
	.cap {
		stroke: var(--color-text);
		stroke-width: 2;
	}
	.hover {
		fill: var(--color-accent-100);
	}
	circle.busy {
		fill: var(--color-accent);
	}
	circle.over {
		fill: var(--color-red);
	}
	.chart-legend {
		display: flex;
		gap: var(--space-3);
		flex-wrap: wrap;
		margin-bottom: var(--space-2);
	}
	.chart-legend span,
	.tip div {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.chart-legend i,
	.tip i {
		width: 10px;
		height: 10px;
		border-radius: 2px;
		display: inline-block;
	}
	.chart-legend i.cap {
		height: 2px;
		width: 14px;
		background: var(--color-text);
		border-radius: 0;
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
	}
</style>
