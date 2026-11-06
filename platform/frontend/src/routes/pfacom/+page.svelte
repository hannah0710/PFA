<script lang="ts">
	import { pc, n, pct, money, days, md, weekday, CHANNELS, COLOR } from '$lib/pfacom/state.svelte';
	import Bars from '$lib/pfacom/Bars.svelte';
	import type { Channel, Outcomes } from '$lib/api/pfacom';

	let r = $derived(pc.result!);
	let s = $derived(r.summary);
	let c = $derived(r.customers);
	let f = $derived(r.funnel);
	let weekly = $derived(r.range.step === 'week');
	let buckets = $derived(weekly ? r.weeks : r.series);
	let bars = $derived(
		buckets.map((b) => ({
			label: md(b.day),
			sub: weekly ? '' : weekday(b.day).slice(1),
			strong: !weekly && ['周六', '周日'].includes(weekday(b.day)),
			parts: b.channels as Record<string, number>
		}))
	);
	let cols = $derived<{ key: Channel | 'all'; label: string; o: Outcomes }[]>([
		...CHANNELS.map((k) => ({ key: k, label: r.channels[k], o: s.by_channel[k] })),
		{ key: 'all', label: '合计', o: s }
	]);
	let creators = $derived(r.by_creator.slice(0, 8));
</script>

<svelte:head>
	<title>总览 — PFA.com 订单</title>
</svelte:head>

<div class="grid-cards">
	<a class="card elev-sm" href="/pfacom/orders">
		<div class="card-kicker">订单</div>
		<div class="card-title">{n(s.orders)}</div>
		<p class="card-body">平均每天 {n(s.per_day, 1)} 单 · {n(s.customers)} 个客户</p>
	</a>
	<a class="card elev-sm" href="/pfacom/orders?channel=self">
		<div class="card-kicker">客户自助下单</div>
		<div class="card-title">{pct(s.self_share)}</div>
		<p class="card-body">{s.by_channel.self.orders} 单自助 · {s.sales_entered} 单销售录入</p>
	</a>
	<a class="card elev-sm" href="/pfacom/orders?outcome=canceled">
		<div class="card-kicker">完成率</div>
		<div class="card-title">{pct(s.completion_rate)}</div>
		<p class="card-body">已结束的 {s.completed + s.canceled} 单里完成 {s.completed} · 进行中 {s.open}</p>
	</a>
	<div class="card elev-sm">
		<div class="card-kicker">完成金额</div>
		<div class="card-title">{money(s.done.amount)}</div>
		<p class="card-body">客单价 {money(s.done.aov)} · 毛利率 {pct(s.done.margin, 1)}</p>
	</div>
	<a class="card elev-sm" href="/pfacom/customers">
		<div class="card-kicker">复购</div>
		<div class="card-title">{pct(c.repeat_share)}</div>
		<p class="card-body">有完成单的 {c.with_completed} 个客户里 {c.repeat} 个完成过 ≥2 单 · 新客户 {c.new}</p>
	</a>
	<a class="card elev-sm" href="/pfacom/fulfillment">
		<div class="card-kicker">发货用时（中位）</div>
		<div class="card-title">{days(r.fulfillment.median)}</div>
		<p class="card-body">{r.fulfillment.target_days} 天内发货 {pct(r.fulfillment.on_target)} · 按应发货日 {pct(r.fulfillment.ship_date_met)}</p>
	</a>
</div>

{#if r.backlog.length || r.unpaid.length}
	<div class="banner" style="margin-top:var(--space-4)">
		现在有 {r.backlog.length} 单已可发货超过 {r.range.backlog_days} 天还没发完，{r.unpaid.length} 单预付款订单还没付款。
		<a href="/pfacom/fulfillment">去看 →</a>
	</div>
{/if}

<div class="section">
	<h2>每{weekly ? '周' : '天'}订单数</h2>
	<div class="chart-legend small">
		{#each CHANNELS as k}<span><i style="background:{COLOR[k]}"></i>{r.channels[k]}</span>{/each}
	</div>
	<Bars {bars} order={CHANNELS} colors={COLOR} ariaLabel="每{weekly ? '周' : '天'}订单数，按下单渠道分色">
		{#snippet tip(i)}
			{@const b = buckets[i]}
			<strong>{weekly ? `${md(b.day)} 那周` : `${md(b.day)} ${weekday(b.day)}`} · {b.total} 单</strong>
			{#each CHANNELS as k}<div><i style="background:{COLOR[k]}"></i>{r.channels[k]} {b.channels[k]}</div>{/each}
			<div class="text-muted">完成 {b.completed} · 取消 {b.canceled} · 进行中 {b.open}</div>
			<div class="text-muted">下单客户 {b.customers}{b.new_customers ? ` · 新客户 ${b.new_customers}` : ''}</div>
		{/snippet}
	</Bars>
	<p class="text-muted small" style="margin-top:var(--space-2)">
		按下单（点 checkout 生成订单）的日期计。没付款的单也先算进来，超时未付会被系统取消，计入"取消"。
		{#if !weekly}超过 70 天自动按周显示。{/if}
	</p>
</div>

<div class="section">
	<h2>三种下单方式对比</h2>
	<div class="table-card table-wrap">
		<table class="table">
			<thead>
				<tr>
					<th></th>
					{#each cols as col}
						<th class="num">
							{#if col.key !== 'all'}<i class="dot" style="background:{COLOR[col.key]}"></i>{/if}{col.label}
						</th>
					{/each}
				</tr>
			</thead>
			<tbody>
				<tr><td>订单</td>{#each cols as col}<td class="num">{n(col.o.orders)}</td>{/each}</tr>
				<tr><td>客户数</td>{#each cols as col}<td class="num">{n(col.o.customers)}</td>{/each}</tr>
				<tr><td>已付款</td>{#each cols as col}<td class="num">{n(col.o.paid)} <span class="text-muted small">{pct(col.o.paid_rate)}</span></td>{/each}</tr>
				<tr><td>已完成</td>{#each cols as col}<td class="num">{n(col.o.completed)}</td>{/each}</tr>
				<tr><td>已取消</td>{#each cols as col}<td class="num">{n(col.o.canceled)}</td>{/each}</tr>
				{#each Object.entries(r.cancel_reasons) as [k, label]}
					<tr class="sub"><td>· {label}</td>{#each cols as col}<td class="num">{n(col.o.cancel_reasons[k as 'timeout'])}</td>{/each}</tr>
				{/each}
				<tr><td>进行中</td>{#each cols as col}<td class="num">{n(col.o.open)}</td>{/each}</tr>
				<tr class="key"><td>完成率</td>{#each cols as col}<td class="num">{pct(col.o.completion_rate)}</td>{/each}</tr>
				<tr><td>完成金额</td>{#each cols as col}<td class="num">{money(col.o.done.amount)}</td>{/each}</tr>
				<tr><td>客单价（完成）</td>{#each cols as col}<td class="num">{money(col.o.done.aov)}</td>{/each}</tr>
				<tr><td>毛利率（完成）</td>{#each cols as col}<td class="num">{pct(col.o.done.margin, 1)}</td>{/each}</tr>
				<tr><td>客户运费 / 货款</td>{#each cols as col}<td class="num">{pct(col.o.done.freight_share, 1)}</td>{/each}</tr>
				<tr><td>发货用时中位</td>{#each cols as col}<td class="num">{days(col.o.lead_median)}</td>{/each}</tr>
			</tbody>
		</table>
	</div>
	<p class="text-muted small">
		<b>客户自助下单</b>：客户在 pfa.com 自己 checkout（门户 PFA Order = 是）。<b>销售报价单下单</b>：订单关联了 CQ 销售报价单。
		<b>销售直接录入</b>：内部账号录入、没有报价单（如义乌社媒组的订单），也包括内部账号在网站上替客户下的单。
		完成率 = 完成 ÷（完成 + 取消），进行中的不算。
		{#if r.excluded.tests || r.excluded.customers}
			未计入：测试客户 {r.excluded.tests} 单{#if r.excluded.customers}、排除客户 {r.excluded.customers} 单{/if}（见设置）。
		{/if}
	</p>
</div>

<div class="section">
	<h2>客户自助下单：从下单到发货</h2>
	<div class="grid-cards" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr))">
		<div class="card"><div class="card-kicker">下单</div><div class="card-title">{f.placed}</div><p class="card-body">点 checkout 生成的订单</p></div>
		<div class="card"><div class="card-kicker">付款</div><div class="card-title">{f.paid}</div><p class="card-body">{pct(f.placed ? f.paid / f.placed : null)} 的下单付了款</p></div>
		<div class="card"><div class="card-kicker">发货完成</div><div class="card-title">{f.completed}</div><p class="card-body">{pct(f.placed ? f.completed / f.placed : null)} · 进行中 {f.open}</p></div>
		<div class="card"><div class="card-kicker">人工介入</div><div class="card-title">{pct(f.touched_rate)}</div><p class="card-body">{f.touched} 单被内部账号改过（改价、改单、转待审核）</p></div>
	</div>
	<p class="text-muted small" style="margin-top:var(--space-2)">
		在线付款（Stripe）{f.online_paid} 单，下单到付款中位 {f.online_pay_hours_median === null ? '—' : `${n(f.online_pay_hours_median, 1)} 小时`}；
		支票、电汇等线下付款按入账日期，下单到入账中位 {days(f.offline_pay_days_median)}。
		付款方式：{#each f.methods as [m, k], i}{i ? '、' : ''}{m} {k}{/each}{#if !f.methods.length}—{/if}。
		{#if !r.run.payments_read}<span class="red">这次没读到付款记录，是否付款按订单的发票状态。</span>{/if}
	</p>
</div>

<div class="section">
	<h2>按周</h2>
	<div class="table-card table-wrap">
		<table class="table">
			<thead>
				<tr>
					<th>周一</th><th class="num">订单</th>
					{#each CHANNELS as k}<th class="num">{r.channels[k]}</th>{/each}
					<th class="num">完成</th><th class="num">取消</th><th class="num">进行中</th><th class="num">完成率</th>
					<th class="num">完成金额</th><th class="num">下单客户</th><th class="num">新客户</th>
				</tr>
			</thead>
			<tbody>
				{#each [...r.weeks].reverse() as w}
					<tr>
						<td class="nowrap">{md(w.day)}</td>
						<td class="num">{w.total}</td>
						{#each CHANNELS as k}<td class="num">{w.channels[k]}</td>{/each}
						<td class="num">{w.completed}</td><td class="num">{w.canceled}</td><td class="num">{w.open}</td>
						<td class="num">{pct(w.completion_rate)}</td>
						<td class="num">{money(w.amount_done)}</td>
						<td class="num">{w.customers}</td><td class="num">{w.new_customers}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	<p class="text-muted small">最近几周的完成率偏低是正常的：很多单还在进行中，等它们结束才算。</p>
</div>

{#if creators.length}
	<div class="section">
		<h2>销售录入：谁录的</h2>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>录入人</th><th class="num">订单</th></tr></thead>
				<tbody>
					{#each creators as [who, k]}<tr><td>{who}</td><td class="num">{k}</td></tr>{/each}
				</tbody>
			</table>
		</div>
	</div>
{/if}

<style>
	.chart-legend {
		display: flex;
		gap: var(--space-3);
		flex-wrap: wrap;
		margin-bottom: var(--space-2);
	}
	.chart-legend span {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.chart-legend i,
	i.dot {
		width: 10px;
		height: 10px;
		border-radius: 2px;
		display: inline-block;
		margin-right: 6px;
	}
	tr.sub td {
		font-size: 12px;
		opacity: 0.7;
	}
	tr.key td {
		font-weight: 600;
	}
</style>
