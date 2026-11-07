<script lang="ts">
	import { ff, md, n } from '$lib/fulfillment/state.svelte';
	import { t } from '$lib/i18n.svelte';
	import type { OrderItem, OrderView, ReadyOrder } from '$lib/api/fulfillment';

	let byRep = $state(false);
	let tiers = $state<Record<string, boolean>>({ A: true, B: true });
	let open = $state<string | null>(null);

	let rows = $derived(ff.result!.ready_now.filter((o) => tiers[o.tier]));
	let later = $derived(ff.result!.later_locked ?? []);
	let groups = $derived.by(() => {
		const out: { title: string; rows: ReadyOrder[] }[] = [];
		if (byRep) {
			const reps = new Map<string, ReadyOrder[]>();
			for (const o of rows) {
				const k = o.rep || t('（无销售）', '(no rep)');
				reps.set(k, [...(reps.get(k) ?? []), o]);
			}
			for (const [rep, list] of [...reps].sort((a, b) => a[0].localeCompare(b[0]))) out.push({ title: `${rep}（${list.length}）`, rows: list });
		} else {
			const overdue = rows.filter((o) => o.overdue_days);
			const due = rows.filter((o) => !o.overdue_days);
			if (overdue.length) out.push({ title: t(`已逾期（${overdue.length}）`, `Overdue (${overdue.length})`), rows: overdue });
			if (due.length) out.push({ title: t(`未到期（${due.length}）`, `Not yet due (${due.length})`), rows: due });
		}
		return out;
	});

	const SHOWN = 2;
	const cs = (v: number | null | undefined) => (v === null || v === undefined ? '—' : n(v, Number.isInteger(v) ? 0 : 2));
	const caseTotal = (o: OrderView) => (o.cases_complete ? cs(o.cases) : `${cs(o.cases)}+`);
	const skuText = (i: OrderItem) => `${i.item} ${n(i.quantity)} ${t('件', 'pcs')}${i.cases !== null ? ` / ${cs(i.cases)} ${t('箱', 'cases')}` : ''}`;
	const toggle = (key: string) => (open = open === key ? null : key);
</script>

<svelte:head>
	<title>{t('现货可履约 — 履约建议', 'Ship from stock — Fulfillment')}</title>
</svelte:head>

{#snippet skus(o: OrderView, key: string)}
	<td class="small nowrap">
		{#each o.items.slice(0, SHOWN) as i}<div>{skuText(i)}</div>{/each}
		{#if o.items.length > SHOWN && open !== key}<div class="text-muted">{t(`… 共 ${o.items.length} 个 SKU`, `… ${o.items.length} SKUs in all`)}</div>{/if}
	</td>
{/snippet}

{#snippet itemTable(o: OrderView, withLocks: boolean)}
	<table class="table small">
		<thead>
			<tr>
				<th>Item</th><th>{t('品名', 'Name')}</th><th class="num">{t('件数', 'Pieces')}</th><th class="num">{t('箱规', 'Case pack')}</th><th class="num">{t('箱数', 'Cases')}</th>
				{#if withLocks}<th class="num">{t('已锁现货', 'Locked on hand')}</th><th class="num">{t('需补锁', 'To lock')}</th>{/if}
			</tr>
		</thead>
		<tbody>
			{#each o.items as i}
				<tr>
					<td>{i.item}</td><td>{i.name}</td><td class="num">{n(i.quantity)}</td>
					<td class="num">{i.case_pack ? n(i.case_pack) : '—'}</td><td class="num">{cs(i.cases)}</td>
					{#if withLocks}
						<td class="num">{n(i.lock_on_hand)}</td>
						<td class="num" class:red={(i.from_free ?? 0) > 0}>{i.from_free ? n(i.from_free) : ''}</td>
					{/if}
				</tr>
			{/each}
		</tbody>
	</table>
	{#if !o.cases_complete}<div class="text-muted small">{t('有 SKU 没有箱规，箱数合计不含它。', "Some SKUs have no case pack; the case total leaves them out.")}</div>{/if}
{/snippet}

<div class="toolbar">
	<span class="text-muted">{t('现货就在仓里，可以直接拣货发货。B 类要先把未锁现货补锁给它。点一行看订单的全部 SKU。', 'The stock is in the warehouse: pick and ship. Tier B needs unlocked stock locked to it first. Click a row for all its SKUs.')}</span>
	<span style="margin-left:auto;display:inline-flex;gap:var(--space-3);align-items:center">
		<label class="field"><input type="checkbox" bind:checked={tiers.A} /> {t('A 已锁足', 'A fully locked')}</label>
		<label class="field"><input type="checkbox" bind:checked={tiers.B} /> {t('B 需先补锁', 'B lock first')}</label>
		<label class="field"><input type="checkbox" bind:checked={byRep} /> {t('按销售分组', 'Group by rep')}</label>
	</span>
</div>

{#if !rows.length}
	<div class="text-muted" style="padding:40px 0;text-align:center">{t('没有现货可发的订单。', 'No orders can ship from stock.')}</div>
{/if}

{#each groups as g}
	<h2 style="font-size:18px;margin:var(--space-4) 0 var(--space-2)">{g.title}</h2>
	<div class="table-card table-wrap">
		<table class="table" style="min-width:1180px">
			<thead>
				<tr>
					<th>SO#</th><th class="nowrap">Agent No.</th><th>PO#</th><th>{t('分类', 'Tier')}</th><th>Ship Date</th><th>Cancel Date</th><th>{t('客户', 'Customer')}</th><th>{t('销售', 'Rep')}</th>
					<th class="num">{t('件数', 'Pieces')}</th><th class="num">{t('箱数', 'Cases')}</th><th class="num">{t('托盘', 'Pallets')}</th><th>{t('SKU（件 / 箱）', 'SKUs (pcs / cases)')}</th>
				</tr>
			</thead>
			<tbody>
				{#each g.rows as o (o.number)}
					<tr onclick={() => toggle(o.number)} style="cursor:pointer;vertical-align:top">
						<td class="so">{o.number}</td>
						<td class="nowrap">{o.agent_no ? `@${o.agent_no}` : ''}</td>
						<td class="nowrap">{o.po_number}</td>
						<td class="nowrap">
							{#if o.needs_lock}<span class="tag tag-amber">{t('B 需先补锁', 'B lock first')}</span>{:else}<span class="tag tag-green">A</span>{/if}
							{#if o.wait_audit}<span class="tag tag-neutral" title={o.lock_note}>{t('待审核', 'Wait Auditing')}</span>{/if}
						</td>
						<td class="nowrap">{md(o.ship_date)}{#if o.overdue_days}<span class="red small">{t(` 逾期 ${o.overdue_days} 天`, ` ${o.overdue_days} d overdue`)}</span>{/if}</td>
						<td class="nowrap" class:red={o.past_cancel}>{md(o.cancel_date)}{o.past_cancel ? t(' 已过', ' passed') : ''}</td>
						<td>{o.customer}{#if o.big_customer} <span class="tag tag-accent">{t('大客户', 'Big customer')}</span>{/if}</td>
						<td class="nowrap">{o.rep}</td>
						<td class="num">{n(o.pieces)}</td>
						<td class="num">{caseTotal(o)}</td>
						<td class="num">{n(o.pallets, 2)}</td>
						{@render skus(o, o.number)}
					</tr>
					{#if open === o.number}
						<tr class="expand">
							<td colspan="12">
								{#if o.needs_lock}<div class="small" style="margin-bottom:4px">{t('「需补锁」是要先从未锁现货补锁的数量。', '"To lock" is the quantity to lock from unlocked stock first.')}</div>{/if}
								{@render itemTable(o, true)}
							</td>
						</tr>
					{/if}
				{/each}
			</tbody>
		</table>
	</div>
{/each}

{#if later.length}
	<div class="section">
		<h2 style="font-size:18px;margin:var(--space-4) 0 var(--space-2)">{t(`窗口外已锁足（${later.length}）`, `Locked, beyond the window (${later.length})`)}</h2>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">
			{t(
				`Ship Date 在窗口（今天 + ${ff.result!.window_days} 天）之后，但每一行都已锁足现货的已确认订单。不参与上面的现货分配，只是提示：客户要提前发的话可以直接发；也请核对 Ship Date 是否填对。`,
				`Confirmed orders shipping after the window (today + ${ff.result!.window_days} days) with every line locked on hand. They take no part in the stock allocation above; just a heads-up: they can ship now if the customer wants them early. Also check the Ship Date is right.`
			)}
		</p>
		<div class="table-card table-wrap">
			<table class="table" style="min-width:1080px">
				<thead>
					<tr>
						<th>SO#</th><th class="nowrap">Agent No.</th><th>PO#</th><th>Ship Date</th><th>Cancel Date</th><th>{t('客户', 'Customer')}</th><th>{t('销售', 'Rep')}</th>
						<th class="num">{t('件数', 'Pieces')}</th><th class="num">{t('箱数', 'Cases')}</th><th class="num">{t('托盘', 'Pallets')}</th><th>{t('SKU（件 / 箱）', 'SKUs (pcs / cases)')}</th><th>{t('备注', 'Note')}</th>
					</tr>
				</thead>
				<tbody>
					{#each later as o (o.number)}
						<tr onclick={() => toggle(`later-${o.number}`)} style="cursor:pointer;vertical-align:top">
							<td class="so">{o.number}</td>
							<td class="nowrap">{o.agent_no ? `@${o.agent_no}` : ''}</td>
							<td class="nowrap">{o.po_number}</td>
							<td class="nowrap">{o.ship_date}</td>
							<td class="nowrap">{o.cancel_date ?? '—'}</td>
							<td>{o.customer}{#if o.big_customer} <span class="tag tag-accent">{t('大客户', 'Big customer')}</span>{/if}</td>
							<td class="nowrap">{o.rep}</td>
							<td class="num">{n(o.pieces)}</td>
							<td class="num">{caseTotal(o)}</td>
							<td class="num">{n(o.pallets, 2)}</td>
							{@render skus(o, `later-${o.number}`)}
							<td class="small text-muted" style="max-width:220px">{o.note}</td>
						</tr>
						{#if open === `later-${o.number}`}
							<tr class="expand"><td colspan="12">{@render itemTable(o, false)}</td></tr>
						{/if}
					{/each}
				</tbody>
			</table>
		</div>
	</div>
{/if}
