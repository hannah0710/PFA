<script lang="ts">
	import { pc, n, pct, money, days, md, when, COLOR } from '$lib/pfacom/state.svelte';
	import Bars from '$lib/pfacom/Bars.svelte';
	import type { LeadGroup } from '$lib/api/pfacom';

	const ONE = { lead: '#2a78d6' };

	let r = $derived(pc.result!);
	let f = $derived(r.fulfillment);
	let bars = $derived(f.buckets.map((b) => ({ label: b.label, parts: { lead: b.count } })));
</script>

<svelte:head>
	<title>履约 — PFA.com 订单</title>
</svelte:head>

<div class="grid-cards">
	<div class="card elev-sm">
		<div class="card-kicker">发货用时（中位）</div>
		<div class="card-title">{days(f.median)}</div>
		<p class="card-body">P90 {days(f.p90)} · 平均 {days(f.mean)} · {f.orders} 张完成单</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{f.target_days} 天内发货</div>
		<div class="card-title">{pct(f.on_target)}</div>
		<p class="card-body">从可发货起算（设置里可改天数）</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">按应发货日发出</div>
		<div class="card-title">{pct(f.ship_date_met)}</div>
		<p class="card-body">{f.ship_date_orders} 张有应发货日的完成单，完成日不晚于应发货日</p>
	</div>
	<a class="card elev-sm" class:hot={r.backlog.length > 0} href="#backlog">
		<div class="card-kicker">待发货积压</div>
		<div class="card-title">{r.backlog.length}</div>
		<p class="card-body">可发货超过 {r.range.backlog_days} 天还没完成</p>
	</a>
	<a class="card elev-sm" href="#unpaid">
		<div class="card-kicker">待付款</div>
		<div class="card-title">{r.unpaid.length}</div>
		<p class="card-body">预付款订单还没付款</p>
	</a>
	<div class="card elev-sm">
		<div class="card-kicker">缺货 / 柜子延误</div>
		<div class="card-title">{f.stock_issues}</div>
		<p class="card-body">本期订单日志里出现"运输单数量不足 / 延迟到货"</p>
	</div>
</div>

<div class="section">
	<h2>发货用时分布</h2>
	<Bars {bars} order={['lead']} colors={ONE} height={190} ariaLabel="完成订单按发货用时分组的单数">
		{#snippet tip(i)}
			<strong>{f.buckets[i].label}</strong>
			<div>{f.buckets[i].count} 单 · {pct(f.orders ? f.buckets[i].count / f.orders : null)}</div>
		{/snippet}
	</Bars>
	<p class="text-muted small" style="margin-top:var(--space-2)">
		发货用时 = 订单完成时间 − 可发货时间。可发货：预付款的单从付款起（支票等线下付款按入账日期，晚于发货的按审核时间），NET / COD 的单从审核起。
		完成时间是门户把订单改成 Completed 的时间。销售单常按客户要的应发货日排期，所以用时长不一定是仓库慢，可对照"按应发货日发出"。
	</p>
</div>

{#snippet groupTable(title: string, groups: LeadGroup[], dot: boolean)}
	<div>
		<h3 class="small-h">{title}</h3>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th></th><th class="num">完成单</th><th class="num">中位</th><th class="num">P90</th><th class="num">{f.target_days} 天内</th></tr></thead>
				<tbody>
					{#each groups as g}
						<tr>
							<td class="nowrap">{#if dot}<i class="dot" style="background:{COLOR[g.name as 'self']}"></i>{/if}{g.label ?? g.name}</td>
							<td class="num">{g.orders}</td><td class="num">{days(g.median)}</td><td class="num">{days(g.p90)}</td><td class="num">{pct(g.on_target)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</div>
{/snippet}

<div class="section groups">
	{@render groupTable('按下单方式', f.by_channel, true)}
	{@render groupTable('按仓库', f.by_warehouse, false)}
	{@render groupTable('按运输方式', f.by_transport, false)}
</div>

<div class="section" id="backlog">
	<h2>待发货积压</h2>
	{#if r.backlog.length}
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>订单</th><th>客户</th><th>渠道</th><th>门户状态</th><th>仓库</th><th class="num">金额</th><th>可发货</th><th>应发货</th><th class="num">已等</th></tr></thead>
				<tbody>
					{#each r.backlog as o}
						<tr>
							<td><a class="so" href="/pfacom/orders?q={o.number}">{o.number}</a></td>
							<td>{o.customer}</td>
							<td class="small nowrap"><i class="dot" style="background:{COLOR[o.channel]}"></i>{r.channels[o.channel]}</td>
							<td class="small">{o.status}{#if o.stock_issue}<div class="red">{o.stock_issue}</div>{/if}</td>
							<td class="small">{o.warehouse}</td>
							<td class="num">{money(o.amount)}</td>
							<td class="small nowrap">{when(o.ready_at)}</td>
							<td class="small nowrap">{md(o.ship_date)}</td>
							<td class="num red">{n(o.waiting_days, 1)} 天</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<p class="text-muted">没有积压。</p>
	{/if}
</div>

<div class="section" id="unpaid">
	<h2>待付款</h2>
	{#if r.unpaid.length}
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>订单</th><th>下单</th><th>客户</th><th>渠道</th><th>门户状态</th><th class="num">金额</th><th class="num">已过</th></tr></thead>
				<tbody>
					{#each r.unpaid as o}
						<tr>
							<td><a class="so" href="/pfacom/orders?q={o.number}">{o.number}</a></td>
							<td class="small nowrap">{when(o.created_at)}</td>
							<td>{o.customer}</td>
							<td class="small nowrap"><i class="dot" style="background:{COLOR[o.channel]}"></i>{r.channels[o.channel]}{#if o.channel !== 'self'}<div class="text-muted">{o.creator}</div>{/if}</td>
							<td class="small">{o.status}</td>
							<td class="num">{money(o.amount)}</td>
							<td class="num" class:red={o.age_hours > 48}>{o.age_hours < 48 ? `${n(o.age_hours)} 小时` : `${n(o.age_hours / 24, 1)} 天`}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<p class="text-muted small">客户自助的单超时未付会被系统自动取消（看下来大约 48 小时）；销售录入的单不会自动取消，要销售跟进或手动取消。</p>
	{:else}
		<p class="text-muted">没有待付款的预付款订单。</p>
	{/if}
	{#if r.stale_open}
		<p class="text-muted small">另有 {r.stale_open} 张试运营开始前的订单一直没结束（多是待审核），不列在这里，可在门户里清理。</p>
	{/if}
</div>

<style>
	i.dot {
		width: 8px;
		height: 8px;
		border-radius: 2px;
		display: inline-block;
		margin-right: 5px;
	}
	.groups {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
		gap: var(--space-4);
	}
	.small-h {
		font-size: 18px;
		margin: 0 0 var(--space-2);
	}
</style>
