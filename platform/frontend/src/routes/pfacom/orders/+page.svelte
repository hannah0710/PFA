<script lang="ts">
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { pc, n, pct, money, md, when, CHANNELS, COLOR, OUTCOME_TAG } from '$lib/pfacom/state.svelte';
	import type { Channel, Outcome, OrderRow } from '$lib/api/pfacom';

	const LIMIT = 300;

	let r = $derived(pc.result!);
	let channel = $derived((page.url.searchParams.get('channel') ?? '') as Channel | '');
	let outcome = $derived((page.url.searchParams.get('outcome') ?? '') as Outcome | '');
	let q = $state(page.url.searchParams.get('q') ?? '');
	let open = $state<string | null>(null);

	function set(key: string, value: string) {
		const u = new URL(page.url);
		if (value) u.searchParams.set(key, value);
		else u.searchParams.delete(key);
		goto(u, { replaceState: true, keepFocus: true, noScroll: true });
	}

	function hit(o: OrderRow, text: string): boolean {
		if (!text) return true;
		const t = text.toLowerCase();
		return [o.number, o.customer, o.quote_number, o.creator, o.state, o.external].some((v) => v.toLowerCase().includes(t));
	}

	let base = $derived(r.orders.filter((o) => hit(o, q.trim())));
	let rows = $derived(base.filter((o) => (!channel || o.channel === channel) && (!outcome || o.outcome === outcome)));
	let count = (pred: (o: OrderRow) => boolean) => base.filter(pred).length;
</script>

<svelte:head>
	<title>订单 — PFA.com 订单</title>
</svelte:head>

<div class="toolbar">
	<span class="pills">
		<button class:on={!channel} onclick={() => set('channel', '')}>全部<span class="n">{base.length}</span></button>
		{#each CHANNELS as k}
			<button class:on={channel === k} onclick={() => set('channel', k)}>
				<i class="dot" style="background:{COLOR[k]}"></i>{r.channels[k]}<span class="n">{count((o) => o.channel === k)}</span>
			</button>
		{/each}
	</span>
	<span class="pills">
		<button class:on={!outcome} onclick={() => set('outcome', '')}>全部状态</button>
		{#each Object.entries(r.outcomes) as [k, label]}
			<button class:on={outcome === k} onclick={() => set('outcome', k)}>{label}<span class="n">{count((o) => o.outcome === k && (!channel || o.channel === channel))}</span></button>
		{/each}
	</span>
	<input class="input" placeholder="订单号 / 客户 / 报价单 / 录入人" bind:value={q} style="min-width:220px" />
</div>

<div class="table-card table-wrap">
	<table class="table">
		<thead>
			<tr>
				<th>订单</th><th>下单</th><th>客户</th><th>渠道</th><th>结果</th>
				<th class="num">金额</th><th>付款</th><th>应发货</th><th>完成 / 取消</th><th class="num">发货用时</th>
			</tr>
		</thead>
		<tbody>
			{#each rows.slice(0, LIMIT) as o (o.id)}
				<tr onclick={() => (open = open === o.id ? null : o.id)} style="cursor:pointer">
					<td class="nowrap"><span class="so">{o.number}</span>{#if o.quote_number}<div class="text-muted small">{o.quote_number}</div>{/if}</td>
					<td class="nowrap small">{when(o.created_at)}</td>
					<td>{o.customer}<div class="text-muted small">{o.state}</div></td>
					<td class="nowrap small"><i class="dot" style="background:{COLOR[o.channel]}"></i>{r.channels[o.channel]}{#if o.channel !== 'self'}<div class="text-muted">{o.creator}</div>{/if}</td>
					<td class="nowrap">
						<span class="tag {OUTCOME_TAG[o.outcome]}">{r.outcomes[o.outcome]}</span>
						{#if o.cancel_reason}<div class="text-muted small">{r.cancel_reasons[o.cancel_reason]}</div>{:else if o.outcome === 'open'}<div class="text-muted small">{o.status}</div>{/if}
					</td>
					<td class="num">{money(o.amount)}</td>
					<td class="nowrap small">{#if o.paid}{o.pay_method || '已付'}<div class="text-muted">{when(o.paid_at)}</div>{:else}<span class="text-muted">{o.term === 'Prepaid' ? '未付' : o.term}</span>{/if}</td>
					<td class="nowrap small">{md(o.ship_date)}</td>
					<td class="nowrap small">{when(o.completed_at ?? o.canceled_at)}</td>
					<td class="num">{o.lead_days === null ? '—' : `${n(o.lead_days, 1)} 天`}</td>
				</tr>
				{#if open === o.id}
					<tr class="expand">
						<td colspan="10">
							<dl class="facts small">
								<dt>门户状态</dt><dd>{o.status}{o.external ? ` · 代理单 ${o.external}` : ''}</dd>
								<dt>仓库 / 运输</dt><dd>{o.warehouse || '—'} · {o.transport || '—'}{#if o.wms_number} · 出库单 {o.wms_number}（{o.wms_status}）{/if}</dd>
								<dt>付款条件</dt><dd>{o.term}{o.pay_by ? ` · 付款期限 ${md(o.pay_by)}` : ''}{o.refunded ? ` · 退款 ${money(o.refunded)}` : ''}</dd>
								<dt>毛利率 / 运费</dt><dd>{pct(o.margin, 1)} · 客户运费 {money(o.freight)} · {n(o.pieces)} 件</dd>
								<dt>时间线</dt>
								<dd>
									下单 {when(o.created_at)}{#if o.paid_at} → 付款 {when(o.paid_at)}{/if}{#if o.ready_at} → 可发货 {when(o.ready_at)}{/if}{#if o.released_at} → 下发仓库 {when(o.released_at)}{/if}{#if o.picked_at} → 拣货完成 {when(o.picked_at)}{/if}{#if o.shipped_at} → 出库 {when(o.shipped_at)}{/if}{#if o.completed_at} → 完成 {when(o.completed_at)}{/if}{#if o.canceled_at} → 取消 {when(o.canceled_at)}（{o.canceled_by}）{/if}
									{#if o.waiting_days !== null}<span class="red"> · 可发货后已等 {n(o.waiting_days, 1)} 天</span>{/if}
								</dd>
								{#if o.touched_by.length}<dt>人工改过</dt><dd>{o.touched_by.join('、')}{o.price_changed ? '（改过价）' : ''}</dd>{/if}
								{#if o.stock_issue}<dt>缺货 / 延误</dt><dd>{o.stock_issue}</dd>{/if}
							</dl>
						</td>
					</tr>
				{/if}
			{:else}
				<tr><td colspan="10" class="text-muted">没有符合条件的订单。</td></tr>
			{/each}
		</tbody>
	</table>
</div>
{#if rows.length > LIMIT}
	<p class="text-muted small">只显示前 {LIMIT} 单（共 {rows.length}），全部见导出的 Excel。</p>
{/if}
<p class="text-muted small">点一行看时间线。时间按 {r.range.timezone}。发货用时 = 出库 − 可发货（出库取 WMS，读不到按门户完成；预付款的单从付款起，其余从审核起）。</p>

<style>
	i.dot {
		width: 8px;
		height: 8px;
		border-radius: 2px;
		display: inline-block;
		margin-right: 5px;
	}
	.facts {
		display: grid;
		grid-template-columns: auto 1fr;
		gap: 4px 16px;
		margin: 0;
	}
	.facts dt {
		opacity: 0.6;
	}
	.facts dd {
		margin: 0;
	}
</style>
