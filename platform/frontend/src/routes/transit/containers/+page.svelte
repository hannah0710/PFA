<script lang="ts">
	import { page } from '$app/state';
	import { tr, picked, md, n, daysLeft } from '$lib/transit/state.svelte';
	import type { ContainerRow } from '$lib/api/transit';

	type Show = 'live' | 'water' | 'receiving' | 'issues' | 'parcel' | 'stale';
	const shows: [Show, string][] = [
		['live', '全部'],
		['water', '海上'],
		['receiving', '收货中'],
		['issues', '有异常'],
		['parcel', '空运 / 快递'],
		['stale', '陈旧记录']
	];

	let r = $derived(tr.result!);
	let show = $state<Show>((page.url.searchParams.get('show') as Show) || 'live');
	let q = $state(page.url.searchParams.get('q') ?? '');
	let open = $state<string | null>(null);

	function matches(c: ContainerRow, text: string): boolean {
		if (!text) return true;
		const t = text.trim().toUpperCase();
		return (
			[c.key, c.container, c.shipment, c.loading_order, c.note].some((v) => v.toUpperCase().includes(t)) ||
			c.lines.some((l) => l.item.toUpperCase() === t || l.name.toUpperCase().includes(t)) ||
			c.orders.some((o) => o.order_number === t)
		);
	}

	let rows = $derived(
		r.containers.filter((c) => {
			if (!picked(c.warehouse) || !matches(c, q)) return false;
			if (show === 'stale') return c.stale;
			if (c.stale) return false;
			if (show === 'parcel') return c.parcel;
			if (show === 'water') return c.on_water && !c.parcel;
			if (show === 'receiving') return c.receiving;
			if (show === 'issues') return c.issues.length > 0;
			return true;
		})
	);
	// When searching for one SKU, show how many of it each container carries.
	let sku = $derived(q.trim().toUpperCase());
	let skuHits = $derived(
		sku ? rows.reduce((a, c) => a + c.lines.filter((l) => l.item.toUpperCase() === sku).reduce((b, l) => b + l.pieces, 0), 0) : 0
	);
</script>

<svelte:head>
	<title>在途柜 — 海运在途</title>
</svelte:head>

<div class="toolbar">
	<span class="seg" role="radiogroup" aria-label="范围">
		{#each shows as [k, label]}
			<label class="seg-opt"><input type="radio" name="show" checked={show === k} onchange={() => (show = k)} />{label}</label>
		{/each}
	</span>
	<input class="input" style="width:280px" placeholder="柜号 / 装柜单 / 运输单 / SKU / 订单号" bind:value={q} />
	<span class="text-muted small">{rows.length} 个柜{#if skuHits} · SKU {sku} 共 {n(skuHits)} 件在途{/if}</span>
</div>

<div class="table-card table-wrap">
	<table class="table" style="min-width:1100px">
		<thead>
			<tr>
				<th>柜号 / 装柜单</th><th>仓库</th><th>状态</th><th>起运</th><th>ETA</th><th>到仓</th><th>还剩</th>
				<th class="num">SKU</th><th class="num">箱</th><th class="num">件</th><th class="num">已锁</th><th>备注</th>
			</tr>
		</thead>
		<tbody>
			{#each rows as c (c.id)}
				<tr style="cursor:pointer;vertical-align:top" class:muted-row={c.stale} onclick={() => (open = open === c.id ? null : c.id)}>
					<td class="nowrap">
						<div class="so">{c.container || (c.parcel ? '空运 / 快递' : '柜号未定')}</div>
						<div class="text-muted small">{c.loading_order} · {c.shipment}</div>
					</td>
					<td>{c.warehouse}<div class="text-muted small">{c.destination}</div></td>
					<td class="nowrap">
						{c.status_name}
						{#each c.issues as g}<div><span class="tag {g === 'stuck' ? 'tag-neutral' : 'tag-red'}">{r.groups[g]}</span></div>{/each}
					</td>
					<td class="nowrap">{md(c.departure)}</td>
					<td class="nowrap">{md(c.eta)}</td>
					<td class="nowrap">{md(c.arrive)}{#if c.arrived}<div class="text-muted small">收货 {md(c.arrived)}</div>{/if}</td>
					<td class="nowrap" class:red={c.on_water && c.days_left !== null && c.days_left < 0}>{c.on_water ? daysLeft(c.days_left) : ''}</td>
					<td class="num">{c.sku_count || '—'}</td>
					<td class="num">{n(c.cases)}</td>
					<td class="num">{n(c.pieces)}{#if c.receiving && c.pieces_received}<div class="text-muted small">已收 {n(c.pieces_received)}</div>{/if}</td>
					<td class="num">{c.locked ? n(c.locked) : ''}</td>
					<td class="small"><div class="clamp" title={c.note}>{c.note}</div></td>
				</tr>
				{#if open === c.id}
					<tr class="expand">
						<td colspan="12">
							{#if c.note.length > 60}<p class="small" style="margin:0 0 var(--space-2);white-space:pre-wrap">{c.note}</p>{/if}
							{#if c.orders.length}
								<div class="small" style="margin-bottom:4px"><strong>等这个柜的订单</strong>（锁在这个柜上的货）</div>
								<table class="table small" style="margin-bottom:var(--space-3)">
									<thead><tr><th>订单</th><th>公司</th><th>客户</th><th>SKU</th><th class="num">件</th><th>Ship</th><th>Cancel</th></tr></thead>
									<tbody>
										{#each c.orders as o}
											<tr>
												<td>{o.order_number}</td>
												<td class="nowrap">{o.corp || '—'}{#if o.external_corp}<div class="text-muted small">外部：{o.external_corp}</div>{/if}</td>
												<td>{o.customer}</td>
												<td>{o.item}</td>
												<td class="num">{n(o.quantity)}</td>
												<td class:red={!!c.arrive && !!o.ship_date && o.ship_date < c.arrive}>{md(o.ship_date)}</td>
												<td class:red={!!c.arrive && !!o.cancel_date && o.cancel_date < c.arrive}>{md(o.cancel_date)}</td>
											</tr>
										{/each}
									</tbody>
								</table>
							{/if}
							{#if c.lines.length}
								<table class="table small">
									<thead>
										<tr><th>SKU</th><th>品名</th><th class="num">箱</th><th class="num">装箱数</th><th class="num">件</th><th class="num">已收</th><th class="num">已锁给订单</th><th>关联单号</th></tr>
									</thead>
									<tbody>
										{#each c.lines as l}
											<tr style:font-weight={sku && l.item.toUpperCase() === sku ? 600 : 400}>
												<td class="nowrap">{l.item || '—'}</td>
												<td>{l.name}</td>
												<td class="num">{n(l.cases)}</td>
												<td class="num">{l.case_pack ? n(l.case_pack) : ''}</td>
												<td class="num">{n(l.pieces)}</td>
												<td class="num">{l.received ? n(l.received) : ''}</td>
												<td class="num">{l.locked ? n(l.locked) : ''}</td>
												<td>{l.related_order}</td>
											</tr>
										{/each}
									</tbody>
								</table>
							{:else}
								<span class="text-muted small">这次数据里没有这个柜的 SKU 明细。</span>
							{/if}
						</td>
					</tr>
				{/if}
			{:else}
				<tr><td colspan="12" class="text-muted" style="text-align:center;padding:var(--space-6)">没有符合条件的柜。</td></tr>
			{/each}
		</tbody>
	</table>
</div>

<style>
	.clamp {
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
		max-width: 240px;
	}
</style>
