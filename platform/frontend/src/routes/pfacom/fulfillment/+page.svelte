<script lang="ts">
	import { pc, n, pct, money, days, md, when, COLOR } from '$lib/pfacom/state.svelte';
	import Bars from '$lib/pfacom/Bars.svelte';
	import { i18n, t } from '$lib/i18n.svelte';
	import type { LeadGroup } from '$lib/api/pfacom';

	const ONE = { lead: '#2a78d6' };

	let r = $derived(pc.result!);
	let f = $derived(r.fulfillment);
	let bars = $derived(f.buckets.map((b) => ({ label: b.label, parts: { lead: b.count } })));
	let stageTotal = $derived(f.stages.reduce((sum, s) => sum + (s.mean ?? 0), 0));
	// Where the listed backlog orders are in the warehouse, so the line matches the table.
	let backlogStages = $derived.by(() => {
		const counts = new Map<string, number>();
		for (const o of r.backlog) {
			const stage = o.wms_status || t('未下发仓库', 'Not released');
			counts.set(stage, (counts.get(stage) ?? 0) + 1);
		}
		return [...counts].sort((a, b) => b[1] - a[1]);
	});
	let readyOpen = $derived(r.pipeline.reduce((sum, [, k]) => sum + k, 0));
</script>

<svelte:head>
	<title>{t('履约 — PFA.com 订单', 'Fulfillment — PFA.com orders')}</title>
</svelte:head>

<div class="grid-cards">
	<div class="card elev-sm">
		<div class="card-kicker">{t('发货用时（中位）', 'Ship time (median)')}</div>
		<div class="card-title">{days(f.median)}</div>
		<p class="card-body">P90 {days(f.p90)} · {t(`平均 ${days(f.mean)} · ${f.orders} 张完成单`, `mean ${days(f.mean)} · ${f.orders} completed orders`)}</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{t(`${f.target_days} 天内发货`, `Shipped within ${f.target_days} days`)}</div>
		<div class="card-title">{pct(f.on_target)}</div>
		<p class="card-body">{t('从可发货起算（设置里可改天数）', 'Counted from ready (the days are in Settings)')}</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{t('按应发货日发出', 'Shipped by ship date')}</div>
		<div class="card-title">{pct(f.ship_date_met)}</div>
		<p class="card-body">{t(`${f.ship_date_orders} 张有应发货日的完成单，出库日不晚于应发货日`, `Of ${f.ship_date_orders} completed orders with a ship date, shipped out no later than it`)}</p>
	</div>
	<a class="card elev-sm" class:hot={r.backlog.length > 0} href="#backlog">
		<div class="card-kicker">{t('待发货积压', 'Backlog')}</div>
		<div class="card-title">{r.backlog.length}</div>
		<p class="card-body">{t(`可发货超过 ${r.range.backlog_days} 天还没完成`, `Ready over ${r.range.backlog_days} days, not completed`)}</p>
	</a>
	<a class="card elev-sm" href="#unpaid">
		<div class="card-kicker">{t('待付款', 'Unpaid')}</div>
		<div class="card-title">{r.unpaid.length}</div>
		<p class="card-body">{t('预付款订单还没付款', 'Prepaid orders not yet paid')}</p>
	</a>
	<div class="card elev-sm">
		<div class="card-kicker">{t('缺货 / 柜子延误', 'Short stock / container delay')}</div>
		<div class="card-title">{f.stock_issues}</div>
		<p class="card-body">{t('本期订单日志里出现"运输单数量不足 / 延迟到货"', 'Order logs this period mention "not enough quantity / delayed for arrival"')}</p>
	</div>
</div>

<div class="section">
	<h2>{t('发货用时分布', 'Ship time distribution')}</h2>
	<Bars {bars} order={['lead']} colors={ONE} height={190} ariaLabel={t('完成订单按发货用时分组的单数', 'Completed orders by ship time')}>
		{#snippet tip(i)}
			<strong>{f.buckets[i].label}</strong>
			<div>{t(`${f.buckets[i].count} 单`, `${f.buckets[i].count} orders`)} · {pct(f.orders ? f.buckets[i].count / f.orders : null)}</div>
		{/snippet}
	</Bars>
	<p class="text-muted small" style="margin-top:var(--space-2)">
		{#if i18n.lang === 'zh'}
			发货用时 = 出库时间 − 可发货时间。出库时间取 WMS 出库单最后一行的出库时间（{f.from_wms} / {f.orders} 单），读不到 WMS 的按门户完成时间（系统在 WMS 出库时自动完成订单，两者是同一刻）。
			可发货：预付款的单从付款起（支票等线下付款按入账日期，晚于发货的按审核时间），NET / COD 的单从审核起。
			销售单常按客户要的应发货日排期，所以用时长不一定是仓库慢，可对照"按应发货日发出"。
		{:else}
			Ship time = shipped out − ready. Shipped out is the last line's ship time on the WMS outbound order ({f.from_wms} / {f.orders} orders); without the WMS it's the portal's completion time (the system completes the order when the WMS ships it, the same moment).
			Ready: a prepaid order from payment (offline payments such as checks go by the booking date, or the audit time if that's after shipping), a NET / COD order from audit.
			Sales orders are often scheduled to the ship date the customer asked for, so a long time isn't necessarily a slow warehouse; compare "shipped by ship date".
		{/if}
	</p>
</div>

<div class="section">
	<h2>{t('用时花在哪', 'Where the time goes')}</h2>
	{#if f.staged}
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>{t('阶段', 'Stage')}</th><th>{t('从 → 到', 'From → to')}</th><th class="num">{t('中位', 'Median')}</th><th class="num">P90</th><th class="num">{t('平均', 'Mean')}</th><th style="width:30%">{t('占平均用时', 'Share of mean time')}</th></tr></thead>
				<tbody>
					{#each f.stages as s}
						<tr>
							<td class="nowrap">{s.label}</td>
							<td class="small text-muted">{s.span}</td>
							<td class="num">{days(s.median)}</td><td class="num">{days(s.p90)}</td><td class="num">{days(s.mean)}</td>
							<td><div class="hbar" style="width:{stageTotal ? ((s.mean ?? 0) / stageTotal) * 100 : 0}%"></div></td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<p class="text-muted small" style="margin-top:var(--space-2)">
			{#if i18n.lang === 'zh'}
				{f.staged} 张有完整 WMS 时间的完成单{#if f.staged < f.orders}（其余 {f.orders - f.staged} 张的仓库明细还没读到：WMS 一次请求太多会把整个 pfa.com 挡掉几分钟，所以每次拉取只补 40 张）{/if}。
				各阶段首尾相接，平均值加起来就是平均发货用时；中位数各自独立，不能相加。
				"等待分配"和"分配拣货"长，多半是在等货或排队；"拣货到出库"长，多半是拣好了在等车或等客户提货。
			{:else}
				{f.staged} completed orders with full WMS times{#if f.staged < f.orders} (the other {f.orders - f.staged} orders' warehouse details aren't read yet: too many WMS requests at once lock all of pfa.com out for minutes, so each pull fills in only 40){/if}.
				The stages run end to end, so their means add up to the mean ship time; the medians stand alone and don't add up.
				A long "Queue" or "Pick" usually means waiting for stock or in line; a long "Ship" usually means picked and waiting for the truck or the customer's pickup.
			{/if}
		</p>
	{:else}
		<p class="text-muted">{r.run.wms_read ? t('这段时间没有带 WMS 时间的完成单。', 'No completed orders with WMS times in this range.') : t('这次没读到 WMS 出库记录，没有分段。', "This pull didn't read the WMS outbound orders, so there are no stages.")}</p>
	{/if}
</div>

{#snippet groupTable(title: string, groups: LeadGroup[], dot: boolean)}
	<div>
		<h3 class="small-h">{title}</h3>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th></th><th class="num">{t('完成单', 'Completed')}</th><th class="num">{t('中位', 'Median')}</th><th class="num">P90</th><th class="num">{t(`${f.target_days} 天内`, `≤ ${f.target_days} days`)}</th></tr></thead>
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
	{@render groupTable(t('按下单方式', 'By channel'), f.by_channel, true)}
	{@render groupTable(t('按仓库', 'By warehouse'), f.by_warehouse, false)}
	{@render groupTable(t('按运输方式', 'By transport'), f.by_transport, false)}
</div>

<div class="section" id="backlog">
	<h2>{t('待发货积压', 'Backlog')}</h2>
	{#if r.backlog.length}
		<p class="small">
			{t(`这 ${r.backlog.length} 单现在在：`, `Where these ${r.backlog.length} orders are now: `)}{#each backlogStages as [stage, k], i}{i ? ' · ' : ''}{stage} <strong>{k}</strong>{/each}
			{#if readyOpen > r.backlog.length}
				<span class="text-muted">
					{t(
						`（另有 ${readyOpen - r.backlog.length} 单能发货但等了不到 ${r.range.backlog_days} 天，不算积压）`,
						`(${readyOpen - r.backlog.length} more can ship but have waited under ${r.range.backlog_days} days, so aren't backlog)`
					)}
				</span>
			{/if}
		</p>
	{/if}
	{#if r.backlog.length}
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>{t('订单', 'Order')}</th><th>{t('客户', 'Customer')}</th><th>{t('渠道 / 人员', 'Channel / people')}</th><th>{t('仓库进度', 'Warehouse progress')}</th><th class="num">{t('金额', 'Amount')}</th><th>{t('付款', 'Payment')}</th><th>{t('可发货', 'Ready')}</th><th>{t('应发货', 'Ship date')}</th><th class="num">{t('已等', 'Waiting')}</th></tr></thead>
				<tbody>
					{#each r.backlog as o}
						<tr>
							<td><a class="so" href="/pfacom/orders?q={o.number}">{o.number}</a></td>
							<td>{o.customer}</td>
							<td class="small">
								<div class="line"><i class="dot" style="background:{COLOR[o.channel]}"></i>{r.channels[o.channel]}</div>
								<div class="line text-muted">{t('销售', 'Rep')} {o.rep || '—'}</div>
								<div class="line text-muted">{t('创建', 'Created by')} {o.creator || '—'}</div>
							</td>
							<td class="small" title={o.wms_number}>
								{o.wms_status || t('未下发仓库', 'Not released')}
								<div class="text-muted">{o.warehouse} · {t('门户', 'portal')} {o.status}</div>
								{#if o.stock_issue}<div class="red">{o.stock_issue}</div>{/if}
							</td>
							<td class="num">{money(o.amount)}</td>
							<td class="small">
								{#if o.paid}{t('已付', 'Paid')}{o.pay_method ? ` · ${o.pay_method}` : ''}{:else if o.partial}<span class="red">{t('部分付款', 'Part paid')}</span><div class="text-muted">{money(o.collected)} / {money(o.amount)}{o.pay_method ? ` · ${o.pay_method}` : ''}</div>{:else}<span class="red">{t('未付', 'Unpaid')}</span>{/if}
								<div class="text-muted">{o.term === 'Prepaid' ? t('预付款', 'Prepaid') : t(`账期 ${o.term}`, `Terms ${o.term}`)}</div>
							</td>
							<td class="small nowrap">{when(o.ready_at)}</td>
							<td class="small nowrap">{md(o.ship_date)}</td>
							<td class="num red nowrap">{t(`${n(o.waiting_days, 1)} 天`, `${n(o.waiting_days, 1)} d`)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<p class="text-muted">{t('没有积压。', 'No backlog.')}</p>
	{/if}
</div>

<div class="section" id="unpaid">
	<h2>{t('待付款', 'Unpaid')}</h2>
	{#if r.unpaid.length}
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>{t('订单', 'Order')}</th><th>{t('下单', 'Placed')}</th><th>{t('客户', 'Customer')}</th><th>{t('渠道', 'Channel')}</th><th>{t('门户状态', 'Portal status')}</th><th class="num">{t('金额', 'Amount')}</th><th class="num">{t('已过', 'Age')}</th></tr></thead>
				<tbody>
					{#each r.unpaid as o}
						<tr>
							<td><a class="so" href="/pfacom/orders?q={o.number}">{o.number}</a></td>
							<td class="small nowrap">{when(o.created_at)}</td>
							<td>{o.customer}</td>
							<td class="small nowrap"><i class="dot" style="background:{COLOR[o.channel]}"></i>{r.channels[o.channel]}{#if o.channel !== 'self'}<div class="text-muted">{o.creator}</div>{/if}</td>
							<td class="small">{o.status}</td>
							<td class="num">{money(o.amount)}{#if o.partial}<div class="text-muted small">{t('已付', 'paid')} {money(o.collected)}</div>{/if}</td>
							<td class="num" class:red={o.age_hours > 48}>{o.age_hours < 48 ? t(`${n(o.age_hours)} 小时`, `${n(o.age_hours)} h`) : t(`${n(o.age_hours / 24, 1)} 天`, `${n(o.age_hours / 24, 1)} d`)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<p class="text-muted small">{t('客户自助的单超时未付会被系统自动取消（看下来大约 48 小时）；销售录入的单不会自动取消，要销售跟进或手动取消。', 'A self-serve order left unpaid is canceled by the system (after about 48 hours, it seems); a sales-entered order is not, so sales must follow up or cancel it by hand.')}</p>
	{:else}
		<p class="text-muted">{t('没有待付款的预付款订单。', 'No unpaid prepaid orders.')}</p>
	{/if}
	{#if r.stale_open}
		<p class="text-muted small">{t(`另有 ${r.stale_open} 张试运营开始前的订单一直没结束（多是待审核），不列在这里，可在门户里清理。`, `Another ${r.stale_open} orders from before the trial launch never closed (mostly awaiting audit); they're not listed here and can be cleaned up in the portal.`)}</p>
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
	.line {
		white-space: nowrap;
	}
	.hbar {
		height: 10px;
		border-radius: 0 4px 4px 0;
		background: #2a78d6;
		min-width: 2px;
	}
	.small-h {
		font-size: 18px;
		margin: 0 0 var(--space-2);
	}
</style>
