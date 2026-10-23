<script lang="ts">
	import { ff, md, stamp } from '$lib/fulfillment/state.svelte';

	let r = $derived(ff.result!);
	let s = $derived(r.summary);
	let excluded = $derived(Object.entries(s.excluded).filter(([k]) => k !== '超出窗口'));
	let picks = $derived(r.pickup.filter((p) => p.kind === 'pick').slice(0, 5));
</script>

<svelte:head>
	<title>概览 — 履约建议</title>
</svelte:head>

<div class="grid-cards">
	<a class="card elev-sm" href="/fulfillment/ready">
		<div class="card-kicker">现货可发</div>
		<div class="card-title">{s.A + s.B}</div>
		<p class="card-body">A 已锁足 {s.A} · B 补锁后可发 {s.B}</p>
	</a>
	<a class="card elev-sm" href="/fulfillment/containers">
		<div class="card-kicker">提柜后可整单发</div>
		<div class="card-title">{s.ready}</div>
		<p class="card-body">共要提 {s.containers} 个柜</p>
	</a>
	<a class="card elev-sm" href="/fulfillment/gaps">
		<div class="card-kicker">仍不能履约</div>
		<div class="card-title">{s.partial + s.waiting}</div>
		<p class="card-body">部分已到 {s.partial} · 所需柜都未到 {s.waiting}</p>
	</a>
	<div class="card elev-sm">
		<div class="card-kicker">范围内订单</div>
		<div class="card-title">{s.orders}</div>
		<p class="card-body">
			Confirmed{#if s.wait_audit} + 待审核 {s.wait_audit} 张{s.wait_audit_big_only ? '（只算大客户）' : ''}{/if}，Ship Date ≤ 今天 + {r.window_days} 天{#if excluded.length}；未计 {excluded.map(([k, v]) => `${k} ${v}`).join('、')}{/if}
		</p>
	</div>
</div>

<div class="section">
	{#if r.arrived.mode === 'eta'}
		<div class="banner">
			已到柜按「ETA 已过{r.arrived.grace_days ? `或在 ${r.arrived.grace_days} 天内` : ''}、还没收货」判断（{r.arrived.count} 个柜）。有实际到柜清单时，到
			<a href="/fulfillment/containers">到柜 + 提柜顺序</a> 粘贴，以清单为准。
		</div>
	{:else}
		<div class="banner ok">已到柜按粘贴的清单判断（{r.arrived.entries} 行，{r.arrived.count} 个柜）。</div>
	{/if}

	{#if s.later_locked}
		<div class="banner">
			另有 {s.later_locked} 张已确认订单 Ship Date 在窗口之后、但已全部锁足现货，见
			<a href="/fulfillment/ready">现货可履约</a> 页底部「窗口外已锁足」。
		</div>
	{/if}
	{#if s.past_cancel.length}
		<div class="banner error">已过 Cancel Date 的订单：{s.past_cancel.join('、')}。发货前请先和客户确认。</div>
	{/if}
	{#if s.stale_locks}
		<div class="banner error">
			有 {s.stale_locks} 行锁在 ETA 很早以前、一直没入库的在途记录上，见 <a href="/fulfillment/gaps">缺口与异常</a>。
		</div>
	{/if}
	{#if r.diff.gone.length}
		<div class="banner">
			和上次拉取（{stamp(r.diff.previous)}）相比，{r.diff.gone.length} 张订单已不在 Confirmed 或待审核里（可能已转 Preparing、已发、取消或删除）：
			{r.diff.gone.map((o) => o.number).join('、')}
		</div>
	{/if}
</div>

{#if picks.length}
	<div class="section">
		<h2>先提这几个柜</h2>
		<div class="table-card table-wrap">
			<table class="table">
				<thead>
					<tr><th>顺序</th><th>柜号 / 装柜单号</th><th>ETA</th><th class="num">依赖订单</th><th class="num">累计可履约</th><th>涉及客户</th></tr>
				</thead>
				<tbody>
					{#each picks as p}
						<tr>
							<td>{p.seq}</td>
							<td class="nowrap"><span class="so">{p.container || '—'}</span> <span class="text-muted small">{p.loading_order}</span></td>
							<td class:red={p.eta_passed}>{md(p.eta)}</td>
							<td class="num">{p.orders}{p.overdue ? `（逾期 ${p.overdue}）` : ''}</td>
							<td class="num">{p.cumulative}</td>
							<td class="small">{p.customers.map((c) => `${c.name} ${c.orders}`).join('、')}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<p class="text-muted small"><a href="/fulfillment/containers">完整提柜顺序 →</a></p>
	</div>
{/if}
