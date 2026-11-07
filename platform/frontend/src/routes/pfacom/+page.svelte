<script lang="ts">
	import { pc, n, pct, money, days, md, weekday, weekdayShort, weekend, CHANNELS, COLOR } from '$lib/pfacom/state.svelte';
	import Bars from '$lib/pfacom/Bars.svelte';
	import { i18n, t } from '$lib/i18n.svelte';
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
			sub: weekly ? '' : weekdayShort(b.day),
			strong: !weekly && weekend(b.day),
			parts: b.channels as Record<string, number>
		}))
	);
	let cols = $derived<{ key: Channel | 'all'; label: string; o: Outcomes }[]>([
		...CHANNELS.map((k) => ({ key: k, label: r.channels[k], o: s.by_channel[k] })),
		{ key: 'all', label: t('合计', 'Total'), o: s }
	]);
	let creators = $derived(r.by_creator.slice(0, 8));
	let perWhat = $derived(weekly ? t('每周订单数', 'Orders per week') : t('每天订单数', 'Orders per day'));
</script>

<svelte:head>
	<title>{t('总览 — PFA.com 订单', 'Overview — PFA.com orders')}</title>
</svelte:head>

<div class="grid-cards">
	<a class="card elev-sm" href="/pfacom/orders">
		<div class="card-kicker">{t('订单', 'Orders')}</div>
		<div class="card-title">{n(s.orders)}</div>
		<p class="card-body">{t(`平均每天 ${n(s.per_day, 1)} 单 · ${n(s.customers)} 个客户`, `${n(s.per_day, 1)} a day on average · ${n(s.customers)} customers`)}</p>
	</a>
	<a class="card elev-sm" href="/pfacom/orders?channel=self">
		<div class="card-kicker">{t('客户自助下单', 'Self-serve orders')}</div>
		<div class="card-title">{pct(s.self_share)}</div>
		<p class="card-body">{t(`${s.by_channel.self.orders} 单自助 · ${s.sales_entered} 单销售录入`, `${s.by_channel.self.orders} self-serve · ${s.sales_entered} entered by sales`)}</p>
	</a>
	<a class="card elev-sm" href="/pfacom/orders?outcome=canceled">
		<div class="card-kicker">{t('完成率', 'Completion rate')}</div>
		<div class="card-title">{pct(s.completion_rate)}</div>
		<p class="card-body">{t(`已结束的 ${s.completed + s.canceled} 单里完成 ${s.completed} · 进行中 ${s.open}`, `${s.completed} completed of ${s.completed + s.canceled} closed · ${s.open} open`)}</p>
	</a>
	<div class="card elev-sm">
		<div class="card-kicker">{t('完成金额', 'Completed amount')}</div>
		<div class="card-title">{money(s.done.amount)}</div>
		<p class="card-body">{t(`客单价 ${money(s.done.aov)} · 毛利率 ${pct(s.done.margin, 1)}`, `AOV ${money(s.done.aov)} · margin ${pct(s.done.margin, 1)}`)}</p>
	</div>
	<a class="card elev-sm" href="/pfacom/customers">
		<div class="card-kicker">{t('复购', 'Repeat buying')}</div>
		<div class="card-title">{pct(c.repeat_share)}</div>
		<p class="card-body">
			{t(
				`有完成单的 ${c.with_completed} 个客户里 ${c.repeat} 个完成过 ≥2 单 · 新客户 ${c.new}`,
				`${c.repeat} of ${c.with_completed} customers with a completed order have completed ≥2 · ${c.new} new`
			)}
		</p>
	</a>
	<a class="card elev-sm" href="/pfacom/fulfillment">
		<div class="card-kicker">{t('发货用时（中位）', 'Ship time (median)')}</div>
		<div class="card-title">{days(r.fulfillment.median)}</div>
		<p class="card-body">
			{t(
				`${r.fulfillment.target_days} 天内发货 ${pct(r.fulfillment.on_target)} · 按应发货日 ${pct(r.fulfillment.ship_date_met)}`,
				`${pct(r.fulfillment.on_target)} shipped within ${r.fulfillment.target_days} days · ${pct(r.fulfillment.ship_date_met)} by ship date`
			)}
		</p>
	</a>
</div>

{#if r.backlog.length || r.unpaid.length}
	<div class="banner" style="margin-top:var(--space-4)">
		{t(
			`现在有 ${r.backlog.length} 单已可发货超过 ${r.range.backlog_days} 天还没发完，${r.unpaid.length} 单预付款订单还没付款。`,
			`${r.backlog.length} orders have been ready for over ${r.range.backlog_days} days without shipping, and ${r.unpaid.length} prepaid orders are still unpaid.`
		)}
		<a href="/pfacom/fulfillment">{t('去看 →', 'View →')}</a>
	</div>
{/if}

<div class="section">
	<h2>{perWhat}</h2>
	<div class="chart-legend small">
		{#each CHANNELS as k}<span><i style="background:{COLOR[k]}"></i>{r.channels[k]}</span>{/each}
	</div>
	<Bars {bars} order={CHANNELS} colors={COLOR} ariaLabel={t(`${perWhat}，按下单渠道分色`, `${perWhat}, coloured by channel`)}>
		{#snippet tip(i)}
			{@const b = buckets[i]}
			<strong>{weekly ? t(`${md(b.day)} 那周`, `Week of ${md(b.day)}`) : `${md(b.day)} ${weekday(b.day)}`} · {t(`${b.total} 单`, `${b.total} orders`)}</strong>
			{#each CHANNELS as k}<div><i style="background:{COLOR[k]}"></i>{r.channels[k]} {b.channels[k]}</div>{/each}
			<div class="text-muted">{t(`完成 ${b.completed} · 取消 ${b.canceled} · 进行中 ${b.open}`, `Completed ${b.completed} · canceled ${b.canceled} · open ${b.open}`)}</div>
			<div class="text-muted">
				{t(`下单客户 ${b.customers}`, `Customers ${b.customers}`)}{b.new_customers ? t(` · 新客户 ${b.new_customers}`, ` · new ${b.new_customers}`) : ''}
			</div>
		{/snippet}
	</Bars>
	<p class="text-muted small" style="margin-top:var(--space-2)">
		{t(
			'按下单（点 checkout 生成订单）的日期计。没付款的单也先算进来，超时未付会被系统取消，计入"取消"。',
			'Counted by the day the order was placed (checkout creates it). Unpaid orders count too; one left unpaid is canceled by the system and counts as "canceled".'
		)}
		{#if !weekly}{t('超过 70 天自动按周显示。', 'Ranges over 70 days show by week.')}{/if}
	</p>
</div>

<div class="section">
	<h2>{t('三种下单方式对比', 'The three ways orders are placed')}</h2>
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
				<tr><td>{t('订单', 'Orders')}</td>{#each cols as col}<td class="num">{n(col.o.orders)}</td>{/each}</tr>
				<tr><td>{t('客户数', 'Customers')}</td>{#each cols as col}<td class="num">{n(col.o.customers)}</td>{/each}</tr>
				<tr><td>{t('已付款', 'Paid')}</td>{#each cols as col}<td class="num">{n(col.o.paid)} <span class="text-muted small">{pct(col.o.paid_rate)}</span></td>{/each}</tr>
				<tr><td>{t('已完成', 'Completed')}</td>{#each cols as col}<td class="num">{n(col.o.completed)}</td>{/each}</tr>
				<tr><td>{t('已取消', 'Canceled')}</td>{#each cols as col}<td class="num">{n(col.o.canceled)}</td>{/each}</tr>
				{#each Object.entries(r.cancel_reasons) as [k, label]}
					<tr class="sub"><td>· {label}</td>{#each cols as col}<td class="num">{n(col.o.cancel_reasons[k as 'timeout'])}</td>{/each}</tr>
				{/each}
				<tr><td>{t('进行中', 'Open')}</td>{#each cols as col}<td class="num">{n(col.o.open)}</td>{/each}</tr>
				<tr class="key"><td>{t('完成率', 'Completion rate')}</td>{#each cols as col}<td class="num">{pct(col.o.completion_rate)}</td>{/each}</tr>
				<tr><td>{t('完成金额', 'Completed amount')}</td>{#each cols as col}<td class="num">{money(col.o.done.amount)}</td>{/each}</tr>
				<tr><td>{t('客单价（完成）', 'AOV (completed)')}</td>{#each cols as col}<td class="num">{money(col.o.done.aov)}</td>{/each}</tr>
				<tr><td>{t('毛利率（完成）', 'Margin (completed)')}</td>{#each cols as col}<td class="num">{pct(col.o.done.margin, 1)}</td>{/each}</tr>
				<tr><td>{t('客户运费 / 货款', 'Customer freight / goods')}</td>{#each cols as col}<td class="num">{pct(col.o.done.freight_share, 1)}</td>{/each}</tr>
				<tr><td>{t('发货用时中位', 'Median ship time')}</td>{#each cols as col}<td class="num">{days(col.o.lead_median)}</td>{/each}</tr>
			</tbody>
		</table>
	</div>
	<p class="text-muted small">
		{#if i18n.lang === 'zh'}
			<b>客户自助下单</b>：客户在 pfa.com 自己 checkout（门户 PFA Order = 是）。<b>销售报价单下单</b>：订单关联了 CQ 销售报价单。
			<b>销售直接录入</b>：内部账号录入、没有报价单（如义乌社媒组的订单），也包括内部账号在网站上替客户下的单。
			完成率 = 完成 ÷（完成 + 取消），进行中的不算。
		{:else}
			<b>Self-serve</b>: the customer checked out on pfa.com themselves (portal PFA Order = yes). <b>Sales quotation</b>: the order is linked to a CQ sales quotation.
			<b>Entered by sales</b>: entered by a staff account without a quotation (e.g. the Yiwu social-media team's orders), including orders a staff account placed on the site for a customer.
			Completion rate = completed ÷ (completed + canceled); open orders don't count.
		{/if}
		{#if r.excluded.tests || r.excluded.customers}
			{t(`未计入：测试客户 ${r.excluded.tests} 单`, `Not counted: ${r.excluded.tests} test-customer orders`)}{#if r.excluded.customers}{t(`、排除客户 ${r.excluded.customers} 单`, `, ${r.excluded.customers} from excluded customers`)}{/if}{t('（见设置）。', ' (see Settings).')}
		{/if}
	</p>
</div>

<div class="section">
	<h2>{t('客户自助下单：从下单到发货', 'Self-serve: from order to shipment')}</h2>
	<div class="grid-cards" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr))">
		<div class="card"><div class="card-kicker">{t('下单', 'Placed')}</div><div class="card-title">{f.placed}</div><p class="card-body">{t('点 checkout 生成的订单', 'Orders created at checkout')}</p></div>
		<div class="card"><div class="card-kicker">{t('付款', 'Paid')}</div><div class="card-title">{f.paid}</div><p class="card-body">{t(`${pct(f.placed ? f.paid / f.placed : null)} 的下单付了款`, `${pct(f.placed ? f.paid / f.placed : null)} of orders were paid`)}</p></div>
		<div class="card"><div class="card-kicker">{t('发货完成', 'Shipped')}</div><div class="card-title">{f.completed}</div><p class="card-body">{pct(f.placed ? f.completed / f.placed : null)} · {t(`进行中 ${f.open}`, `${f.open} open`)}</p></div>
		<div class="card"><div class="card-kicker">{t('人工介入', 'Staff touched')}</div><div class="card-title">{pct(f.touched_rate)}</div><p class="card-body">{t(`${f.touched} 单被内部账号改过（改价、改单、转待审核）`, `${f.touched} orders changed by a staff account (price, items, sent back to audit)`)}</p></div>
	</div>
	<p class="text-muted small" style="margin-top:var(--space-2)">
		{t(
			`在线付款（Stripe）${f.online_paid} 单，下单到付款中位 ${f.online_pay_hours_median === null ? '—' : `${n(f.online_pay_hours_median, 1)} 小时`}；`,
			`${f.online_paid} paid online (Stripe), median ${f.online_pay_hours_median === null ? '—' : `${n(f.online_pay_hours_median, 1)} hours`} from order to payment; `
		)}
		{t(
			`支票、电汇等线下付款按入账日期，下单到入账中位 ${days(f.offline_pay_days_median)}。`,
			`offline payments (check, wire…) go by the date booked, median ${days(f.offline_pay_days_median)} from order to booking.`
		)}
		{t('付款方式：', 'Pay methods: ')}{#each f.methods as [m, k], i}{i ? t('、', ', ') : ''}{m} {k}{/each}{#if !f.methods.length}—{/if}{t('。', '.')}
		{#if !r.run.payments_read}<span class="red">{t('这次没读到付款记录，是否付款按订单的发票状态。', "This pull didn't read payments; paid follows the order's invoice status.")}</span>{/if}
	</p>
</div>

<div class="section">
	<h2>{t('按周', 'By week')}</h2>
	<div class="table-card table-wrap">
		<table class="table">
			<thead>
				<tr>
					<th>{t('周一', 'Monday')}</th><th class="num">{t('订单', 'Orders')}</th>
					{#each CHANNELS as k}<th class="num">{r.channels[k]}</th>{/each}
					<th class="num">{t('完成', 'Completed')}</th><th class="num">{t('取消', 'Canceled')}</th><th class="num">{t('进行中', 'Open')}</th><th class="num">{t('完成率', 'Completion')}</th>
					<th class="num">{t('完成金额', 'Completed amount')}</th><th class="num">{t('下单客户', 'Customers')}</th><th class="num">{t('新客户', 'New')}</th>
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
	<p class="text-muted small">{t('最近几周的完成率偏低是正常的：很多单还在进行中，等它们结束才算。', "Recent weeks' completion rates run low: many orders are still open and only count once they close.")}</p>
</div>

{#if creators.length}
	<div class="section">
		<h2>{t('销售录入：谁录的', 'Sales-entered: by whom')}</h2>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>{t('录入人', 'Entered by')}</th><th class="num">{t('订单', 'Orders')}</th></tr></thead>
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
