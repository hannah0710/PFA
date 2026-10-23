<script lang="ts">
	const COVERED = ['covered', 'by_item'];
	import { ff, md, n } from '$lib/fulfillment/state.svelte';

	let r = $derived(ff.result!);
	let gaps = $derived(r.c_orders.filter((o) => o.status !== 'ready'));
</script>

<svelte:head>
	<title>缺口与异常 — 履约建议</title>
</svelte:head>

<h2 style="font-size:22px;margin:0 0 var(--space-2)">仍不能整单履约的订单（{gaps.length}）</h2>
<p class="text-muted small" style="margin:0 0 var(--space-2)">
	C 类订单里，按现在的已到柜还凑不齐的。替代柜是别的已到柜里也有这个 SKU、未锁数量够的，可作为改锁建议——先在系统里确认那里的未锁数量。
</p>

{#if gaps.length}
	<div class="table-card table-wrap">
		<table class="table" style="min-width:1080px">
			<thead>
				<tr><th>SO#</th><th>Ship Date</th><th>客户</th><th>状态</th><th>Item</th><th class="num">仍缺</th><th class="num">锁在途</th><th>原因</th><th>锁定的柜</th><th>替代柜</th></tr>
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
									{md(o.ship_date)}{#if o.overdue_days}<div class="red small">逾期 {o.overdue_days} 天</div>{/if}
								</td>
								<td rowspan={o.lines.filter((x) => !COVERED.includes(x.state)).length}>{o.customer}{#if o.wait_audit} <span class="tag tag-neutral">待审核</span>{/if}</td>
								<td class="small" rowspan={o.lines.filter((x) => !COVERED.includes(x.state)).length}>
									<span class="tag {o.status === 'partial' ? 'tag-amber' : 'tag-neutral'}" style="white-space:nowrap" title={o.status_zh}>{o.status === 'partial' ? '部分已到' : '柜都未到'}</span>
								</td>
							{/if}
							<td class="nowrap">{l.item}<div class="text-muted small">{l.name}</div></td>
							<td class="num">{n(l.remaining)}</td>
							<td class="num">{n(l.locked)}</td>
							<td class="small">
								{l.state_zh}
								{#if l.stale.length}<div class="red">锁在异常在途记录：{l.stale.join('、')}</div>{/if}
							</td>
							<td class="small">{l.containers.join('、') || '—'}</td>
							<td class="small">
								{#each l.alternatives as a}<div>{a.container}（未锁 {n(a.unlocked)}）</div>{/each}
							</td>
						</tr>
					{/each}
				{/each}
			</tbody>
		</table>
	</div>
{:else}
	<div class="banner ok">C 类订单都能在提柜后整单履约。</div>
{/if}

<div class="section">
	<h2>异常在途</h2>
	<p class="text-muted small" style="margin:0 0 var(--space-2)">锁在 ETA 很早以前（超过设置里的天数）、一直没入库的在途记录上的订单行。系统显示在途，实际可能早已不存在。</p>
	{#if r.anomalies.stale_locks.length}
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>SO#</th><th>Item</th><th class="num">数量</th><th>ETA</th><th>柜号</th><th>装柜单号</th><th>运输单号</th><th>状态</th></tr></thead>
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
		<div class="text-muted small">没有。</div>
	{/if}
</div>

{#if r.anomalies.status_mismatch.length}
	<div class="section">
		<h2>表头到货状态和逐行判断不一致</h2>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">订单表头的 arrivalStatus 和按逐行锁货算出的结果不同，请在系统里核对。</p>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>SO#</th><th>表头</th><th>逐行判断</th></tr></thead>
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
		<h2>上次拉取后消失的订单</h2>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">上次在窗口内、这次已不在 Confirmed 或待审核里：可能已转 Preparing、已发货、被取消或删除。</p>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>SO#</th><th>Ship Date</th><th>客户</th><th>销售</th></tr></thead>
				<tbody>
					{#each r.diff.gone as o}
						<tr><td class="so">{o.number}</td><td>{md(o.ship_date)}</td><td>{o.customer}</td><td>{o.rep}</td></tr>
					{/each}
				</tbody>
			</table>
		</div>
	</div>
{/if}
