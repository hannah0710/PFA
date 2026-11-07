<script lang="ts">
	import { pc, n, pct, money, md, days, CHANNELS, COLOR } from '$lib/pfacom/state.svelte';
	import { t } from '$lib/i18n.svelte';
	import type { CustomerRow } from '$lib/api/pfacom';

	type View = 'all' | 'new' | 'repeat' | 'once' | 'quiet';
	const QUIET = 30;

	let r = $derived(pc.result!);
	let c = $derived(r.customers);
	let view = $state<View>('all');
	let q = $state('');

	let views = $derived<{ key: View; label: string; pred: (x: CustomerRow) => boolean }[]>([
		{ key: 'all', label: t('全部', 'All'), pred: () => true },
		{ key: 'new', label: t('本期新客户', 'New this period'), pred: (x) => x.new_in_range },
		{ key: 'repeat', label: t('复购客户', 'Repeat customers'), pred: (x) => x.repeat },
		{ key: 'once', label: t('只完成过一单', 'One completed order'), pred: (x) => x.completed === 1 },
		{ key: 'quiet', label: t(`${QUIET} 天没下单`, `No order in ${QUIET} days`), pred: (x) => x.days_since_last >= QUIET && x.completed > 0 }
	]);
	let rows = $derived(
		r.customer_rows.filter(
			(x) => views.find((v) => v.key === view)!.pred(x) && (!q.trim() || x.customer.toLowerCase().includes(q.trim().toLowerCase()))
		)
	);
	let maxState = $derived(Math.max(1, ...r.by_state.map(([, k]) => k)));
</script>

<svelte:head>
	<title>{t('客户与复购 — PFA.com 订单', 'Customers & repeat — PFA.com orders')}</title>
</svelte:head>

<div class="grid-cards">
	<div class="card elev-sm">
		<div class="card-kicker">{t('下单客户', 'Ordering customers')}</div>
		<div class="card-title">{c.active}</div>
		<p class="card-body">{t(`新客户 ${c.new} · 老客户 ${c.returning}（这期之前就下过单）`, `${c.new} new · ${c.returning} returning (ordered before this period)`)}</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{t('复购客户占比', 'Repeat customer share')}</div>
		<div class="card-title">{pct(c.repeat_share)}</div>
		<p class="card-body">
			{t(
				`本期有完成单的 ${c.with_completed} 个客户里，${c.repeat} 个累计完成过 ≥2 单`,
				`Of ${c.with_completed} customers with a completed order this period, ${c.repeat} have completed ≥2 in all`
			)}
		</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{t(`${c.window_days} 天复购率`, `${c.window_days}-day repurchase rate`)}</div>
		<div class="card-title">{pct(c.repurchase_rate)}</div>
		<p class="card-body">
			{t(
				`首单完成满 ${c.window_days} 天的 ${c.cohort} 个客户里，${c.repurchased} 个在 ${c.window_days} 天内又完成了一单`,
				`Of ${c.cohort} customers whose first order completed ${c.window_days}+ days ago, ${c.repurchased} completed another within ${c.window_days} days`
			)}
		</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{t('下单间隔（中位）', 'Order gap (median)')}</div>
		<div class="card-title">{days(c.gap_median)}</div>
		<p class="card-body">{t('同一客户相邻两张完成单', "Between a customer's consecutive completed orders")}</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{t('从销售转自助', 'Sales → self-serve')}</div>
		<div class="card-title">{c.migrated}</div>
		<p class="card-body">
			{t(
				`首单由销售录入的 ${c.sales_first} 个客户里，后来自己在网站下过单的（${pct(c.migrated_rate)}）`,
				`Of ${c.sales_first} customers whose first order was entered by sales, those who later ordered on the site themselves (${pct(c.migrated_rate)})`
			)}
		</p>
	</div>
</div>
<p class="text-muted small" style="margin-top:var(--space-2)">
	{t(
		`客户的累计数字用 PFA.com 全部历史订单（不限日期），新 / 老客户按首单日期判断。${c.window_days} 天复购率首单还不满 ${c.window_days} 天的客户不算，试运营初期这个分母会比较小。`,
		`A customer's totals use all PFA.com orders ever (any date); new vs. returning goes by the first order's date. The ${c.window_days}-day repurchase rate leaves out customers whose first order is younger than ${c.window_days} days, so early in the trial its base is small.`
	)}
</p>

<div class="section">
	<h2>{t('客户', 'Customers')}</h2>
	<div class="toolbar">
		<span class="pills">
			{#each views as v}
				<button class:on={view === v.key} onclick={() => (view = v.key)}>{v.label}<span class="n">{r.customer_rows.filter(v.pred).length}</span></button>
			{/each}
		</span>
		<input class="input" placeholder={t('客户名', 'Customer name')} bind:value={q} />
	</div>
	<div class="table-card table-wrap">
		<table class="table">
			<thead>
				<tr>
					<th>{t('客户', 'Customer')}</th><th>{t('州', 'State')}</th><th>{t('首单', 'First order')}</th><th>{t('最近下单', 'Last order')}</th>
					<th class="num">{t('累计订单', 'Orders')}</th><th class="num">{t('完成', 'Completed')}</th><th class="num">{t('取消', 'Canceled')}</th><th class="num">{t('完成金额', 'Completed amount')}</th>
					<th>{t('渠道', 'Channels')}</th><th class="num">{t('本期', 'This period')}</th>
				</tr>
			</thead>
			<tbody>
				{#each rows.slice(0, 300) as x (x.customer_id)}
					<tr>
						<td>
							<a href="/pfacom/orders?q={encodeURIComponent(x.customer)}">{x.customer}</a>
							{#if x.new_in_range}<span class="tag tag-accent">{t('新', 'New')}</span>{/if}
							{#if x.repeat}<span class="tag tag-green">{t('复购', 'Repeat')}</span>{/if}
						</td>
						<td class="small">{x.state}</td>
						<td class="nowrap small">{md(x.first_order)} <i class="dot" title={r.channels[x.first_channel]} style="background:{COLOR[x.first_channel]}"></i></td>
						<td class="nowrap small">{md(x.last_order)} <span class="text-muted">{t(`${x.days_since_last} 天前`, `${x.days_since_last} d ago`)}</span></td>
						<td class="num">{x.orders}</td><td class="num">{x.completed}</td><td class="num">{x.canceled}</td>
						<td class="num">{money(x.amount_done)}</td>
						<td class="nowrap small">
							{#each CHANNELS as k}{#if x.channels[k]}<span class="ch"><i class="dot" style="background:{COLOR[k]}"></i>{x.channels[k]}</span>{/if}{/each}
						</td>
						<td class="num">{x.orders_in_range}</td>
					</tr>
				{:else}
					<tr><td colspan="10" class="text-muted">{t('没有符合条件的客户。', 'No customers match.')}</td></tr>
				{/each}
			</tbody>
		</table>
	</div>
	<p class="text-muted small">
		{t('渠道：', 'Channels: ')}<i class="dot" style="background:{COLOR.self}"></i>{r.channels.self}
		<i class="dot" style="background:{COLOR.quote}"></i>{r.channels.quote}
		<i class="dot" style="background:{COLOR.staff}"></i>{r.channels.staff}{t('；首单旁的色块是首单的渠道。', "; the swatch beside the first order is that order's channel.")}
		{#if rows.length > 300}{t('只显示前 300 个，全部见导出的 Excel。', 'Showing the first 300; the exported Excel has them all.')}{/if}
	</p>
</div>

<div class="section">
	<h2>{t('按州（本期订单）', 'By state (orders this period)')}</h2>
	<div class="table-card table-wrap">
		<table class="table">
			<tbody>
				{#each r.by_state as [st, k]}
					<tr>
						<td style="width:60px">{st}</td>
						<td><div class="hbar" style="width:{(k / maxState) * 100}%"></div></td>
						<td class="num" style="width:60px">{n(k)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
</div>

<style>
	i.dot {
		width: 8px;
		height: 8px;
		border-radius: 2px;
		display: inline-block;
		margin: 0 3px 0 6px;
	}
	.ch {
		margin-right: 4px;
	}
	.hbar {
		height: 10px;
		border-radius: 0 4px 4px 0;
		background: var(--color-accent-400);
		min-width: 2px;
	}
</style>
