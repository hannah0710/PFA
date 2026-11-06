<script lang="ts">
	import { pc, n, pct, money, md, days, CHANNELS, COLOR } from '$lib/pfacom/state.svelte';
	import type { CustomerRow } from '$lib/api/pfacom';

	type View = 'all' | 'new' | 'repeat' | 'once' | 'quiet';
	const QUIET = 30;

	let r = $derived(pc.result!);
	let c = $derived(r.customers);
	let view = $state<View>('all');
	let q = $state('');

	const views: { key: View; label: string; pred: (x: CustomerRow) => boolean }[] = [
		{ key: 'all', label: '全部', pred: () => true },
		{ key: 'new', label: '本期新客户', pred: (x) => x.new_in_range },
		{ key: 'repeat', label: '复购客户', pred: (x) => x.repeat },
		{ key: 'once', label: '只完成过一单', pred: (x) => x.completed === 1 },
		{ key: 'quiet', label: `${QUIET} 天没下单`, pred: (x) => x.days_since_last >= QUIET && x.completed > 0 }
	];
	let rows = $derived(
		r.customer_rows.filter(
			(x) => views.find((v) => v.key === view)!.pred(x) && (!q.trim() || x.customer.toLowerCase().includes(q.trim().toLowerCase()))
		)
	);
	let maxState = $derived(Math.max(1, ...r.by_state.map(([, k]) => k)));
</script>

<svelte:head>
	<title>客户与复购 — PFA.com 订单</title>
</svelte:head>

<div class="grid-cards">
	<div class="card elev-sm">
		<div class="card-kicker">下单客户</div>
		<div class="card-title">{c.active}</div>
		<p class="card-body">新客户 {c.new} · 老客户 {c.returning}（这期之前就下过单）</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">复购客户占比</div>
		<div class="card-title">{pct(c.repeat_share)}</div>
		<p class="card-body">本期有完成单的 {c.with_completed} 个客户里，{c.repeat} 个累计完成过 ≥2 单</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">{c.window_days} 天复购率</div>
		<div class="card-title">{pct(c.repurchase_rate)}</div>
		<p class="card-body">首单完成满 {c.window_days} 天的 {c.cohort} 个客户里，{c.repurchased} 个在 {c.window_days} 天内又完成了一单</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">下单间隔（中位）</div>
		<div class="card-title">{days(c.gap_median)}</div>
		<p class="card-body">同一客户相邻两张完成单</p>
	</div>
	<div class="card elev-sm">
		<div class="card-kicker">从销售转自助</div>
		<div class="card-title">{c.migrated}</div>
		<p class="card-body">首单由销售录入的 {c.sales_first} 个客户里，后来自己在网站下过单的（{pct(c.migrated_rate)}）</p>
	</div>
</div>
<p class="text-muted small" style="margin-top:var(--space-2)">
	客户的累计数字用 PFA.com 全部历史订单（不限日期），新 / 老客户按首单日期判断。{c.window_days} 天复购率首单还不满 {c.window_days} 天的客户不算，试运营初期这个分母会比较小。
</p>

<div class="section">
	<h2>客户</h2>
	<div class="toolbar">
		<span class="pills">
			{#each views as v}
				<button class:on={view === v.key} onclick={() => (view = v.key)}>{v.label}<span class="n">{r.customer_rows.filter(v.pred).length}</span></button>
			{/each}
		</span>
		<input class="input" placeholder="客户名" bind:value={q} />
	</div>
	<div class="table-card table-wrap">
		<table class="table">
			<thead>
				<tr>
					<th>客户</th><th>州</th><th>首单</th><th>最近下单</th>
					<th class="num">累计订单</th><th class="num">完成</th><th class="num">取消</th><th class="num">完成金额</th>
					<th>渠道</th><th class="num">本期</th>
				</tr>
			</thead>
			<tbody>
				{#each rows.slice(0, 300) as x (x.customer_id)}
					<tr>
						<td>
							<a href="/pfacom/orders?q={encodeURIComponent(x.customer)}">{x.customer}</a>
							{#if x.new_in_range}<span class="tag tag-accent">新</span>{/if}
							{#if x.repeat}<span class="tag tag-green">复购</span>{/if}
						</td>
						<td class="small">{x.state}</td>
						<td class="nowrap small">{md(x.first_order)} <i class="dot" title={r.channels[x.first_channel]} style="background:{COLOR[x.first_channel]}"></i></td>
						<td class="nowrap small">{md(x.last_order)} <span class="text-muted">{x.days_since_last} 天前</span></td>
						<td class="num">{x.orders}</td><td class="num">{x.completed}</td><td class="num">{x.canceled}</td>
						<td class="num">{money(x.amount_done)}</td>
						<td class="nowrap small">
							{#each CHANNELS as k}{#if x.channels[k]}<span class="ch"><i class="dot" style="background:{COLOR[k]}"></i>{x.channels[k]}</span>{/if}{/each}
						</td>
						<td class="num">{x.orders_in_range}</td>
					</tr>
				{:else}
					<tr><td colspan="10" class="text-muted">没有符合条件的客户。</td></tr>
				{/each}
			</tbody>
		</table>
	</div>
	<p class="text-muted small">
		渠道：<i class="dot" style="background:{COLOR.self}"></i>{r.channels.self}
		<i class="dot" style="background:{COLOR.quote}"></i>{r.channels.quote}
		<i class="dot" style="background:{COLOR.staff}"></i>{r.channels.staff}；首单旁的色块是首单的渠道。
		{#if rows.length > 300}只显示前 300 个，全部见导出的 Excel。{/if}
	</p>
</div>

<div class="section">
	<h2>按州（本期订单）</h2>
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
