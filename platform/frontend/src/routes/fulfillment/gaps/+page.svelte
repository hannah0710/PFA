<script lang="ts">
	const COVERED = ['covered', 'by_item'];
	import { ff, md, n } from '$lib/fulfillment/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let r = $derived(ff.result!);
	let gaps = $derived(r.c_orders.filter((o) => o.status !== 'ready'));
</script>

<svelte:head>
	<title>{t('缺口与异常 — 履约建议', 'Gaps & anomalies — Fulfillment')}</title>
</svelte:head>

<h2 style="font-size:22px;margin:0 0 var(--space-2)">{t(`仍不能整单履约的订单（${gaps.length}）`, `Orders that still can't ship whole (${gaps.length})`)}</h2>
<p class="text-muted small" style="margin:0 0 var(--space-2)">
	{t(
		'C 类订单里，按现在的已到柜还凑不齐的。替代柜是别的已到柜里也有这个 SKU、未锁数量够的，可作为改锁建议——先在系统里确认那里的未锁数量。',
		"C orders the containers arrived so far can't complete. An alternative container is another arrived one with enough of the SKU unlocked: a relock suggestion. Confirm its unlocked quantity in the system first."
	)}
</p>

{#if gaps.length}
	<div class="table-card table-wrap">
		<table class="table" style="min-width:1080px">
			<thead>
				<tr><th>SO#</th><th>Ship Date</th><th>{t('客户', 'Customer')}</th><th>{t('状态', 'Status')}</th><th>Item</th><th class="num">{t('仍缺', 'Still short')}</th><th class="num">{t('锁在途', 'Locked in transit')}</th><th>{t('原因', 'Reason')}</th><th>{t('锁定的柜', 'Locked containers')}</th><th>{t('替代柜', 'Alternatives')}</th></tr>
			</thead>
			<tbody>
				{#each gaps as o (o.number)}
					{#each o.lines.filter((l) => !COVERED.includes(l.state)) as l, i}
						<tr style="vertical-align:top">
							{#if i === 0}
								<td class="so" rowspan={o.lines.filter((x) => !COVERED.includes(x.state)).length}>
									{o.number}{#if o.agent_no}<div class="text-muted small">@{o.agent_no}</div>{/if}{#if o.po_number}<div class="text-muted small nowrap">PO#{o.po_number}</div>{/if}
								</td>
								<td class="nowrap" rowspan={o.lines.filter((x) => !COVERED.includes(x.state)).length}>
									{md(o.ship_date)}{#if o.overdue_days}<div class="red small">{t(`逾期 ${o.overdue_days} 天`, `${o.overdue_days} d overdue`)}</div>{/if}
								</td>
								<td rowspan={o.lines.filter((x) => !COVERED.includes(x.state)).length}>{o.customer}{#if o.wait_audit} <span class="tag tag-neutral">{t('待审核', 'Wait Auditing')}</span>{/if}</td>
								<td class="small" rowspan={o.lines.filter((x) => !COVERED.includes(x.state)).length}>
									<span class="tag {o.status === 'partial' ? 'tag-amber' : 'tag-neutral'}" style="white-space:nowrap" title={o.status_zh}>{o.status === 'partial' ? t('部分已到', 'Partly arrived') : t('柜都未到', 'None arrived')}</span>
								</td>
							{/if}
							<td class="nowrap">{l.item}<div class="text-muted small">{l.name}</div></td>
							<td class="num">{n(l.remaining)}</td>
							<td class="num">{n(l.locked)}</td>
							<td class="small">
								{l.state_zh}
								{#if l.stale.length}<div class="red">{t('锁在异常在途记录：', 'Locked on stale in-transit records: ')}{l.stale.join(t('、', ', '))}</div>{/if}
							</td>
							<td class="small">{l.containers.join(t('、', ', ')) || '—'}</td>
							<td class="small">
								{#each l.alternatives as a}<div>{a.container}{t(`（未锁 ${n(a.unlocked)}）`, ` (${n(a.unlocked)} unlocked)`)}</div>{/each}
							</td>
						</tr>
					{/each}
				{/each}
			</tbody>
		</table>
	</div>
{:else}
	<div class="banner ok">{t('C 类订单都能在提柜后整单履约。', 'Every C order can ship whole once its containers are picked up.')}</div>
{/if}

<div class="section">
	<h2>{t('异常在途', 'Stale in transit')}</h2>
	<p class="text-muted small" style="margin:0 0 var(--space-2)">{t('锁在 ETA 很早以前（超过设置里的天数）、一直没入库的在途记录上的订单行。系统显示在途，实际可能早已不存在。', 'Order lines locked on in-transit records whose ETA is long past (more than the days in Settings) and were never received. The system shows them in transit; they may be long gone.')}</p>
	{#if r.anomalies.stale_locks.length}
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>SO#</th><th>Item</th><th class="num">{t('数量', 'Quantity')}</th><th>ETA</th><th>{t('柜号', 'Container')}</th><th>{t('装柜单号', 'Loading order')}</th><th>{t('运输单号', 'Transport order')}</th><th>{t('状态', 'Status')}</th></tr></thead>
				<tbody>
					{#each r.anomalies.stale_locks as s}
						<tr>
							<td class="so">{s.order}</td><td>{s.item}</td><td class="num">{n(s.quantity)}</td>
							<td class="red nowrap">{s.eta}</td><td>{s.container}</td><td>{s.loading_order}</td><td>{s.shipment}</td><td>{s.status}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<div class="text-muted small">{t('没有。', 'None.')}</div>
	{/if}
</div>

{#if r.anomalies.status_mismatch.length}
	<div class="section">
		<h2>{t('表头到货状态和逐行判断不一致', "Header arrival status disagrees with the lines")}</h2>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">{t('订单表头的 arrivalStatus 和按逐行锁货算出的结果不同，请在系统里核对。', "The order header's arrivalStatus differs from what the line-by-line locks give; check it in the system.")}</p>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>SO#</th><th>{t('表头', 'Header')}</th><th>{t('逐行判断', 'By lines')}</th></tr></thead>
				<tbody>
					{#each r.anomalies.status_mismatch as m}
						<tr><td class="so">{m.order}</td><td>{m.header}</td><td>{m.tier}</td></tr>
					{/each}
				</tbody>
			</table>
		</div>
	</div>
{/if}

{#if r.diff.gone.length}
	<div class="section">
		<h2>{t('上次拉取后消失的订单', 'Orders gone since the last pull')}</h2>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">{t('上次在窗口内、这次已不在 Confirmed 或待审核里：可能已转 Preparing、已发货、被取消或删除。', 'In the window last time, no longer Confirmed or Wait Auditing now: maybe Preparing, shipped, canceled or deleted.')}</p>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>SO#</th><th>Ship Date</th><th>{t('客户', 'Customer')}</th><th>{t('销售', 'Rep')}</th></tr></thead>
				<tbody>
					{#each r.diff.gone as o}
						<tr><td class="so">{o.number}</td><td>{md(o.ship_date)}</td><td>{o.customer}</td><td>{o.rep}</td></tr>
					{/each}
				</tbody>
			</table>
		</div>
	</div>
{/if}
