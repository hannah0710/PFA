<script lang="ts">
	import { ff, md, n } from '$lib/fulfillment/state.svelte';
	import type { ReadyOrder } from '$lib/api/fulfillment';

	let byRep = $state(false);
	let tiers = $state<Record<string, boolean>>({ A: true, B: true });
	let open = $state<string | null>(null);

	let rows = $derived(ff.result!.ready_now.filter((o) => tiers[o.tier]));
	let groups = $derived.by(() => {
		const out: { title: string; rows: ReadyOrder[] }[] = [];
		if (byRep) {
			const reps = new Map<string, ReadyOrder[]>();
			for (const o of rows) {
				const k = o.rep || '（无销售）';
				reps.set(k, [...(reps.get(k) ?? []), o]);
			}
			for (const [rep, list] of [...reps].sort((a, b) => a[0].localeCompare(b[0]))) out.push({ title: `${rep}（${list.length}）`, rows: list });
		} else {
			const overdue = rows.filter((o) => o.overdue_days);
			const due = rows.filter((o) => !o.overdue_days);
			if (overdue.length) out.push({ title: `已逾期（${overdue.length}）`, rows: overdue });
			if (due.length) out.push({ title: `未到期（${due.length}）`, rows: due });
		}
		return out;
	});
</script>

<svelte:head>
	<title>现货可履约 — 履约建议</title>
</svelte:head>

<div class="toolbar">
	<span class="text-muted">现货就在仓里，可以直接拣货发货。B 类要先把未锁现货补锁给它。</span>
	<span style="margin-left:auto;display:inline-flex;gap:var(--space-3);align-items:center">
		<label class="field"><input type="checkbox" bind:checked={tiers.A} /> A 已锁足</label>
		<label class="field"><input type="checkbox" bind:checked={tiers.B} /> B 需先补锁</label>
		<label class="field"><input type="checkbox" bind:checked={byRep} /> 按销售分组</label>
	</span>
</div>

{#if !rows.length}
	<div class="text-muted" style="padding:40px 0;text-align:center">没有现货可发的订单。</div>
{/if}

{#each groups as g}
	<h2 style="font-size:18px;margin:var(--space-4) 0 var(--space-2)">{g.title}</h2>
	<div class="table-card table-wrap">
		<table class="table" style="min-width:860px">
			<thead>
				<tr>
					<th>SO#</th><th class="nowrap">Agent No.</th><th>PO#</th><th>分类</th><th>Ship Date</th><th>Cancel Date</th><th>客户</th><th>销售</th>
					<th class="num">件数</th><th class="num">托盘</th>
				</tr>
			</thead>
			<tbody>
				{#each g.rows as o (o.number)}
					<tr onclick={() => (open = open === o.number ? null : o.number)} style:cursor={o.needs_lock ? 'pointer' : 'default'}>
						<td class="so">{o.number}</td>
						<td class="nowrap">{o.agent_no ? `@${o.agent_no}` : ''}</td>
						<td class="nowrap">{o.po_number}</td>
						<td class="nowrap">
							{#if o.needs_lock}<span class="tag tag-amber">B 需先补锁</span>{:else}<span class="tag tag-green">A</span>{/if}
							{#if o.wait_audit}<span class="tag tag-neutral" title={o.lock_note}>待审核</span>{/if}
						</td>
						<td class="nowrap">{md(o.ship_date)}{#if o.overdue_days}<span class="red small"> 逾期 {o.overdue_days} 天</span>{/if}</td>
						<td class="nowrap" class:red={o.past_cancel}>{md(o.cancel_date)}{o.past_cancel ? ' 已过' : ''}</td>
						<td>{o.customer}{#if o.big_customer} <span class="tag tag-accent">大客户</span>{/if}</td>
						<td class="nowrap">{o.rep}</td>
						<td class="num">{n(o.pieces)}</td>
						<td class="num">{n(o.pallets, 2)}</td>
					</tr>
					{#if open === o.number && o.to_lock.length}
						<tr class="expand">
							<td colspan="10">
								<div class="small" style="margin-bottom:4px">要补锁的行（从未锁现货）：</div>
								<table class="table small">
									<thead><tr><th>Item</th><th>品名</th><th class="num">订单数量</th><th class="num">已锁现货</th><th class="num">需补锁</th></tr></thead>
									<tbody>
										{#each o.to_lock as l}
											<tr><td>{l.item}</td><td>{l.name}</td><td class="num">{n(l.quantity)}</td><td class="num">{n(l.lock_on_hand)}</td><td class="num">{n(l.from_free)}</td></tr>
										{/each}
									</tbody>
								</table>
							</td>
						</tr>
					{/if}
				{/each}
			</tbody>
		</table>
	</div>
{/each}
