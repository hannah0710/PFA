<script lang="ts">
	import { ff, md, stamp } from '$lib/fulfillment/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let r = $derived(ff.result!);
	let s = $derived(r.summary);
	let excluded = $derived(Object.entries(s.excluded).filter(([k]) => k !== t('超出窗口', 'Beyond the window')));
	let picks = $derived(r.pickup.filter((p) => p.kind === 'pick').slice(0, 5));
</script>

<svelte:head>
	<title>{t('概览 — 履约建议', 'Overview — Fulfillment')}</title>
</svelte:head>

<div class="grid-cards">
	<a class="card elev-sm" href="/fulfillment/ready">
		<div class="card-kicker">{t('现货可发', 'Ship from stock')}</div>
		<div class="card-title">{s.A + s.B}</div>
		<p class="card-body">{t(`A 已锁足 ${s.A} · B 补锁后可发 ${s.B}`, `A fully locked ${s.A} · B once locked ${s.B}`)}</p>
	</a>
	<a class="card elev-sm" href="/fulfillment/containers">
		<div class="card-kicker">{t('提柜后可整单发', 'Whole order ships after pickup')}</div>
		<div class="card-title">{s.ready}</div>
		<p class="card-body">{t(`共要提 ${s.containers} 个柜`, `${s.containers} containers to pick up`)}</p>
	</a>
	<a class="card elev-sm" href="/fulfillment/gaps">
		<div class="card-kicker">{t('仍不能履约', 'Still cannot ship')}</div>
		<div class="card-title">{s.partial + s.waiting}</div>
		<p class="card-body">{t(`部分已到 ${s.partial} · 所需柜都未到 ${s.waiting}`, `Partly arrived ${s.partial} · none arrived ${s.waiting}`)}</p>
	</a>
	<div class="card elev-sm">
		<div class="card-kicker">{t('范围内订单', 'Orders in scope')}</div>
		<div class="card-title">{s.orders}</div>
		<p class="card-body">
			Confirmed{#if s.wait_audit}{t(` + 待审核 ${s.wait_audit} 张`, ` + ${s.wait_audit} Wait Auditing`)}{s.wait_audit_big_only ? t('（只算大客户）', ' (big customers only)') : ''}{/if}{t(`，Ship Date ≤ 今天 + ${r.window_days} 天`, `, Ship Date ≤ today + ${r.window_days} days`)}{#if excluded.length}{t('；未计 ', '; not counted: ')}{excluded.map(([k, v]) => `${k} ${v}`).join(t('、', ', '))}{/if}
		</p>
	</div>
</div>

<div class="section">
	{#if r.arrived.mode === 'eta'}
		<div class="banner">
			{t(
				`已到柜按「ETA 已过${r.arrived.grace_days ? `或在 ${r.arrived.grace_days} 天内` : ''}、还没收货」判断（${r.arrived.count} 个柜）。有实际到柜清单时，到`,
				`Arrived means "past ETA${r.arrived.grace_days ? ` or due within ${r.arrived.grace_days} days` : ''}, not yet received" (${r.arrived.count} containers). With a real arrived list, paste it in`
			)}
			<a href="/fulfillment/containers">{t('到柜 + 提柜顺序', 'Arrived + pickup order')}</a>{t(' 粘贴，以清单为准。', '; the list then decides.')}
		</div>
	{:else}
		<div class="banner ok">{t(`已到柜按粘贴的清单判断（${r.arrived.entries} 行，${r.arrived.count} 个柜）。`, `Arrived follows the pasted list (${r.arrived.entries} lines, ${r.arrived.count} containers).`)}</div>
	{/if}

	{#if s.later_locked}
		<div class="banner">
			{t(`另有 ${s.later_locked} 张已确认订单 Ship Date 在窗口之后、但已全部锁足现货，见`, `Another ${s.later_locked} confirmed orders ship after the window but are fully locked on hand; see`)}
			<a href="/fulfillment/ready">{t('现货可履约', 'Ship from stock')}</a>{t(' 页底部「窗口外已锁足」。', ', "Locked, beyond the window" at the bottom.')}
		</div>
	{/if}
	{#if s.past_cancel.length}
		<div class="banner error">{t('已过 Cancel Date 的订单：', 'Orders past their Cancel Date: ')}{s.past_cancel.join(t('、', ', '))}{t('。发货前请先和客户确认。', '. Confirm with the customer before shipping.')}</div>
	{/if}
	{#if s.stale_locks}
		<div class="banner error">
			{t(`有 ${s.stale_locks} 行锁在 ETA 很早以前、一直没入库的在途记录上，见`, `${s.stale_locks} lines are locked on in-transit records with a long-past ETA that were never received; see`)} <a href="/fulfillment/gaps">{t('缺口与异常', 'Gaps & anomalies')}</a>{t('。', '.')}
		</div>
	{/if}
	{#if r.diff.gone.length}
		<div class="banner">
			{t(
				`和上次拉取（${stamp(r.diff.previous)}）相比，${r.diff.gone.length} 张订单已不在 Confirmed 或待审核里（可能已转 Preparing、已发、取消或删除）：`,
				`Since the last pull (${stamp(r.diff.previous)}), ${r.diff.gone.length} orders are no longer Confirmed or Wait Auditing (maybe Preparing, shipped, canceled or deleted): `
			)}
			{r.diff.gone.map((o) => o.number).join(t('、', ', '))}
		</div>
	{/if}
</div>

{#if picks.length}
	<div class="section">
		<h2>{t('先提这几个柜', 'Pick these up first')}</h2>
		<div class="table-card table-wrap">
			<table class="table">
				<thead>
					<tr><th>{t('顺序', 'Seq')}</th><th>{t('柜号 / 装柜单号', 'Container / loading order')}</th><th>ETA</th><th class="num">{t('依赖订单', 'Orders waiting')}</th><th class="num">{t('累计可履约', 'Shippable so far')}</th><th>{t('涉及客户', 'Customers')}</th></tr>
				</thead>
				<tbody>
					{#each picks as p}
						<tr>
							<td>{p.seq}</td>
							<td class="nowrap"><span class="so">{p.container || '—'}</span> <span class="text-muted small">{p.loading_order}</span></td>
							<td class:red={p.eta_passed}>{md(p.eta)}</td>
							<td class="num">{p.orders}{p.overdue ? t(`（逾期 ${p.overdue}）`, ` (${p.overdue} overdue)`) : ''}</td>
							<td class="num">{p.cumulative}</td>
							<td class="small">{p.customers.map((c) => `${c.name} ${c.orders}`).join(t('、', ', '))}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<p class="text-muted small"><a href="/fulfillment/containers">{t('完整提柜顺序 →', 'Full pickup order →')}</a></p>
	</div>
{/if}
