<script lang="ts">
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { pc, n, pct, money, md, when, CHANNELS, COLOR, OUTCOME_TAG } from '$lib/pfacom/state.svelte';
	import { t } from '$lib/i18n.svelte';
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
	<title>{t('订单 — PFA.com 订单', 'Orders — PFA.com orders')}</title>
</svelte:head>

<div class="toolbar">
	<span class="pills">
		<button class:on={!channel} onclick={() => set('channel', '')}>{t('全部', 'All')}<span class="n">{base.length}</span></button>
		{#each CHANNELS as k}
			<button class:on={channel === k} onclick={() => set('channel', k)}>
				<i class="dot" style="background:{COLOR[k]}"></i>{r.channels[k]}<span class="n">{count((o) => o.channel === k)}</span>
			</button>
		{/each}
	</span>
	<span class="pills">
		<button class:on={!outcome} onclick={() => set('outcome', '')}>{t('全部状态', 'Any outcome')}</button>
		{#each Object.entries(r.outcomes) as [k, label]}
			<button class:on={outcome === k} onclick={() => set('outcome', k)}>{label}<span class="n">{count((o) => o.outcome === k && (!channel || o.channel === channel))}</span></button>
		{/each}
	</span>
	<input class="input" placeholder={t('订单号 / 客户 / 报价单 / 录入人', 'Order / customer / quotation / entered by')} bind:value={q} style="min-width:220px" />
</div>

<div class="table-card table-wrap">
	<table class="table">
		<thead>
			<tr>
				<th>{t('订单', 'Order')}</th><th>{t('下单', 'Placed')}</th><th>{t('客户', 'Customer')}</th><th>{t('渠道', 'Channel')}</th><th>{t('结果', 'Outcome')}</th>
				<th class="num">{t('金额', 'Amount')}</th><th>{t('付款', 'Payment')}</th><th>{t('应发货', 'Ship date')}</th><th>{t('完成 / 取消', 'Completed / canceled')}</th><th class="num">{t('发货用时', 'Ship time')}</th>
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
					<td class="nowrap small">{#if o.paid}{o.pay_method || t('已付', 'Paid')}<div class="text-muted">{when(o.paid_at)}</div>{:else if o.partial}<span class="red">{t('部分付款', 'Part paid')}</span><div class="text-muted">{money(o.collected)} / {money(o.amount)}</div>{:else}<span class="text-muted">{o.term === 'Prepaid' ? t('未付', 'Unpaid') : o.term}</span>{/if}</td>
					<td class="nowrap small">{md(o.ship_date)}</td>
					<td class="nowrap small">{when(o.completed_at ?? o.canceled_at)}</td>
					<td class="num">{o.lead_days === null ? '—' : t(`${n(o.lead_days, 1)} 天`, `${n(o.lead_days, 1)} d`)}</td>
				</tr>
				{#if open === o.id}
					<tr class="expand">
						<td colspan="10">
							<dl class="facts small">
								<dt>{t('门户状态', 'Portal status')}</dt><dd>{o.status}{o.external ? t(` · 代理单 ${o.external}`, ` · agent order ${o.external}`) : ''}</dd>
								<dt>{t('仓库 / 运输', 'Warehouse / transport')}</dt><dd>{o.warehouse || '—'} · {o.transport || '—'}{#if o.wms_number} · {t('出库单', 'outbound order')} {o.wms_number}（{o.wms_status}）{/if}</dd>
								<dt>{t('付款条件', 'Terms')}</dt><dd>{o.term}{o.pay_by ? t(` · 付款期限 ${md(o.pay_by)}`, ` · pay by ${md(o.pay_by)}`) : ''}{o.refunded ? t(` · 退款 ${money(o.refunded)}`, ` · refunded ${money(o.refunded)}`) : ''}</dd>
								<dt>{t('毛利率 / 运费', 'Margin / freight')}</dt><dd>{pct(o.margin, 1)} · {t('客户运费', 'customer freight')} {money(o.freight)} · {t(`${n(o.pieces)} 件`, `${n(o.pieces)} pcs`)}</dd>
								<dt>{t('时间线', 'Timeline')}</dt>
								<dd>
									{t('下单', 'Placed')} {when(o.created_at)}{#if o.paid_at} → {t('付款', 'paid')} {when(o.paid_at)}{/if}{#if o.ready_at} → {t('可发货', 'ready')} {when(o.ready_at)}{/if}{#if o.released_at} → {t('下发仓库', 'released')} {when(o.released_at)}{/if}{#if o.picked_at} → {t('拣货完成', 'picked')} {when(o.picked_at)}{/if}{#if o.shipped_at} → {t('出库', 'shipped out')} {when(o.shipped_at)}{/if}{#if o.completed_at} → {t('完成', 'completed')} {when(o.completed_at)}{/if}{#if o.canceled_at} → {t('取消', 'canceled')} {when(o.canceled_at)}（{o.canceled_by}）{/if}
									{#if o.waiting_days !== null}<span class="red">{t(` · 可发货后已等 ${n(o.waiting_days, 1)} 天`, ` · waiting ${n(o.waiting_days, 1)} days since ready`)}</span>{/if}
								</dd>
								{#if o.touched_by.length}<dt>{t('人工改过', 'Changed by staff')}</dt><dd>{o.touched_by.join(t('、', ', '))}{o.price_changed ? t('（改过价）', ' (price changed)') : ''}</dd>{/if}
								{#if o.stock_issue}<dt>{t('缺货 / 延误', 'Short / delayed')}</dt><dd>{o.stock_issue}</dd>{/if}
							</dl>
						</td>
					</tr>
				{/if}
			{:else}
				<tr><td colspan="10" class="text-muted">{t('没有符合条件的订单。', 'No orders match.')}</td></tr>
			{/each}
		</tbody>
	</table>
</div>
{#if rows.length > LIMIT}
	<p class="text-muted small">{t(`只显示前 ${LIMIT} 单（共 ${rows.length}），全部见导出的 Excel。`, `Showing the first ${LIMIT} of ${rows.length}; the exported Excel has them all.`)}</p>
{/if}
<p class="text-muted small">
	{t(
		`点一行看时间线。时间按 ${r.range.timezone}。发货用时 = 出库 − 可发货（出库取 WMS，读不到按门户完成；预付款的单从付款起，其余从审核起）。`,
		`Click a row for its timeline. Times in ${r.range.timezone}. Ship time = shipped out − ready (shipped out from the WMS, else the portal's completion; a prepaid order is ready once paid, any other once audited).`
	)}
</p>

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
