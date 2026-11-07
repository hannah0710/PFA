<script lang="ts">
	import { tr, picked, md, n, weekday, weekdayShort, unassigned, SERIES, OTHER, SEVERITY } from '$lib/transit/state.svelte';
	import { t } from '$lib/i18n.svelte';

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
	let issues = $derived(r.issues.filter((i) => picked(i.warehouse || unassigned())));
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
	<title>{t('总览 — 海运在途', 'Overview — Ocean transit')}</title>
</svelte:head>

<div class="grid-cards">
	<a class="card elev-sm" href="/transit/containers">
		<div class="card-kicker">{t('海上', 'At sea')}</div>
		<div class="card-title">{counts.on_water}</div>
		<p class="card-body">{t(`个柜 · ${n(counts.pieces)} 件`, `containers · ${n(counts.pieces)} pcs`)}{#if counts.receiving}{t(` · 收货中 ${counts.receiving}`, ` · ${counts.receiving} receiving`)}{/if}</p>
	</a>
	<a class="card elev-sm" href="/transit/calendar">
		<div class="card-kicker">{t('7 天内到仓', 'Arriving within 7 days')}</div>
		<div class="card-title">{counts.soon}</div>
		<p class="card-body">{t('个柜（含 ETA 已过、还没收货的）', 'containers (including those past ETA, not yet received)')}</p>
	</a>
	<a class="card elev-sm" href="/transit/calendar">
		<div class="card-kicker">{t('卸柜压力', 'Unloading load')}</div>
		<div class="card-title" class:red={pressure > 0}>{pressure}</div>
		<p class="card-body">{t(`未来 ${DAYS} 天里卸不完、要顺延的天数`, `Days in the next ${DAYS} that can't unload everything and roll over`)}</p>
	</a>
	<a class="card elev-sm" href="/transit/exceptions">
		<div class="card-kicker">{t('异常', 'Exceptions')}</div>
		<div class="card-title" class:red={issues.some((i) => i.severity === 'high')}>{issues.length}</div>
		<p class="card-body">
			{#each Object.entries(r.groups) as [g, label], i}{i ? ' · ' : ''}{label} {issues.filter((x) => x.group === g).length}{/each}
		</p>
	</a>
</div>

{#if r.moves.length}
	<div class="banner" style="margin-top:var(--space-4)">
		{t(`最近有 ${r.moves.length} 次改了目标仓`, `The destination warehouse changed ${r.moves.length} times recently`)}{#if r.moves.some((m) => m.orders.some((o) => o.side === 'from'))}{t('，其中有原仓订单锁在柜上', ', some with old-warehouse orders locked on the container')}{/if}{t('。', '.')}
		<a href="/transit/moves">{t('看调仓 →', 'View moves →')}</a>
	</div>
{/if}

<div class="section">
	<h2>{t(`未来 ${DAYS} 天每天到几个柜`, `Containers arriving per day, next ${DAYS} days`)}</h2>
	{#if bars.length}
		<div class="chart-legend small">
			{#each cal as c}
				<span><i style="background:{color[c.warehouse]}"></i>{c.warehouse}</span>
			{/each}
			<span><i class="cap"></i>{t('当天能卸', 'Can unload that day')}</span>
		</div>
		<div class="chart" role="img" aria-label={t(`未来 ${DAYS} 天每天到柜数，按仓分色；横线是当天能卸的柜数`, `Containers arriving per day for ${DAYS} days, coloured by warehouse; the tick is that day's unloading capacity`)}>
			<svg viewBox="0 0 {W} {H}" width="100%" preserveAspectRatio="xMidYMid meet">
				{#each ticks as tick}
					<line x1={PAD.left} x2={W - PAD.right} y1={y(tick)} y2={y(tick)} class="grid" />
					<text x={PAD.left - 6} y={y(tick) + 4} text-anchor="end" class="axis">{tick}</text>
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
					<text x={cx} y={H - PAD.bottom + 29} text-anchor="middle" class="axis">{weekdayShort(b.day)}</text>
					{#if b.level !== 'ok'}<circle cx={cx} cy={H - 4} r="3" class={b.level} pointer-events="none" />{/if}
				{/each}
			</svg>
			{#if hover !== null}
				{@const b = bars[hover]}
				<div class="tip small" style="left:{((PAD.left + step * hover + step / 2) / W) * 100}%">
					<strong>{md(b.day)} {weekday(b.day)}</strong>
					{#each b.parts as p}<div><i style="background:{color[p.warehouse]}"></i>{p.warehouse} {t('到', 'arriving')} {p.count}</div>{/each}
					<div class="text-muted">{t('能卸', 'Capacity')} {b.capacity}{b.backlog ? t(` · 当天卸不完 ${b.backlog}`, ` · ${b.backlog} left over`) : ''}</div>
				</div>
			{/if}
		</div>
		<p class="text-muted small" style="margin-top:var(--space-2)">
			{t('到柜日 = ETA + 设置里的偏移天数；ETA 已过还没收货的柜算在今天。底部圆点：', 'Arrival day = ETA + the offset in Settings; containers past ETA and not yet received count today. Dots below: ')}<span class="tag tag-amber">{t('黄', 'amber')}</span> {t('有柜要顺延到下一天，', 'some roll over to the next day, ')}<span class="tag tag-red">{t('红', 'red')}</span> {t('积压超过一天的量。', 'over a day of backlog.')}
			<a href="/transit/calendar">{t('按仓看明细 →', 'Details by warehouse →')}</a>
		</p>
	{:else}
		<p class="text-muted">{t('所选仓库未来没有预计到柜。', 'No containers expected at the chosen warehouse.')}</p>
	{/if}
</div>

<div class="section">
	<h2>{t('各仓', 'By warehouse')}</h2>
	<div class="table-card table-wrap">
		<table class="table">
			<thead><tr><th>{t('仓库', 'Warehouse')}</th><th class="num">{t('海上', 'At sea')}</th><th class="num">{t('7 天内到', 'Within 7 days')}</th><th class="num">{t('收货中', 'Receiving')}</th><th class="num">{t('异常', 'Exceptions')}</th></tr></thead>
			<tbody>
				{#each s.by_warehouse.filter((w) => picked(w.warehouse)) as w}
					<tr>
						<td>{w.warehouse}</td>
						<td class="num">{w.on_water}</td>
						<td class="num">{w.arriving_soon}</td>
						<td class="num">{w.receiving}</td>
						<td class="num">{r.issues.filter((i) => (i.warehouse || unassigned()) === w.warehouse).length}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	<p class="text-muted small">
		{t('只算整柜。', 'Full containers only.')}{#if s.parcels}{t(` 没有柜号的空运 / 快递 ${s.parcels} 票不计入，`, ` ${s.parcels} air / express shipments without a container number aren't counted; `)}<a href="/transit/containers?show=parcel">{t('单独看', 'see them apart')}</a>{t('。', '.')}{/if}
		{#if s.stale}{t(`ETA 早于设置的陈旧天数仍未收货的 ${s.stale} 个运输单也不计入，见 `, `Nor are ${s.stale} transport orders past the stale days in Settings and never received; see `)}<a href="/transit/exceptions">{t('异常', 'Exceptions')}</a>{t('。', '.')}{/if}
	</p>
</div>

{#if top.length}
	<div class="section">
		<h2>{t('先看这几条', 'Look at these first')}</h2>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>{t('严重度', 'Severity')}</th><th>{t('柜', 'Container')}</th><th>{t('仓库', 'Warehouse')}</th><th>{t('问题', 'Issue')}</th><th>{t('说明', 'Detail')}</th></tr></thead>
				<tbody>
					{#each top as i}
						<tr>
							<td><span class="tag {SEVERITY[i.severity].tag}">{SEVERITY[i.severity].label}</span></td>
							<td class="nowrap"><a class="so" href="/transit/containers?q={encodeURIComponent(i.key)}">{i.key}</a></td>
							<td>{i.warehouse || unassigned()}</td>
							<td>{i.title}</td>
							<td class="small clamp">{i.detail}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<p class="text-muted small"><a href="/transit/exceptions">{t('全部异常 →', 'All exceptions →')}</a></p>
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
