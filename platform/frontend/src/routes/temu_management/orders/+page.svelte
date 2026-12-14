<script lang="ts">
	import { onMount } from 'svelte';
	import { tm, n, when } from '$lib/temu_management/state.svelte';
	import { api, type Order } from '$lib/api/temu_management';
	import { onLang, t } from '$lib/i18n.svelte';
	import Thumb from '$lib/temu_management/Thumb.svelte';

	let days = $state(30);
	let orders = $state<Order[]>([]);
	let loading = $state(false);
	let error = $state('');
	let warehouse = $state('');
	let search = $state('');

	async function load() {
		loading = true;
		error = '';
		try {
			orders = await api.orders(days);
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}
	onMount(() => {
		load();
		return onLang(load);
	});
	// A finished refresh brings new orders.
	$effect(() => {
		if (tm.job?.status === 'done') load();
	});

	const cancelled = (o: Order) => (o.status ?? 0) < 0 || o.status_name.toLowerCase().includes('cancel');
	// A shipped item's picture: its catalog SKU is the retail SKU or its prefix (X-A → X).
	function picture(productNumber: string): string {
		const imgs = tm.result?.images ?? {};
		const want = productNumber.toUpperCase();
		if (imgs[want]) return imgs[want];
		const hit = Object.keys(imgs)
			.filter((k) => want.startsWith(k + '-'))
			.sort((a, b) => b.length - a.length)[0];
		return hit ? imgs[hit] : '';
	}
	let listingByTemu = $derived(new Map((tm.result?.listings ?? []).filter((l) => l.temu_sku_id).map((l) => [l.temu_sku_id, l])));
	let warehouses = $derived([...new Set(orders.map((o) => o.warehouse))].sort());
	let rows = $derived(
		orders.filter((o) => {
			if (warehouse && o.warehouse !== warehouse) return false;
			if (!search) return true;
			const want = search.trim().toUpperCase();
			return (
				o.number.toUpperCase().includes(want) ||
				o.lines.some(
					(l) =>
						l.shop_sku.includes(want) ||
						l.shop_name.toUpperCase().includes(want) ||
						l.items.some((i) => i.product_number.toUpperCase().includes(want))
				)
			);
		})
	);
	let live = $derived(rows.filter((o) => !cancelled(o)));
	let perWarehouse = $derived(
		warehouses.map((w) => {
			const os = live.filter((o) => o.warehouse === w);
			const pcs = os.reduce((a, o) => a + o.lines.reduce((b, l) => b + l.items.reduce((c, i) => c + i.quantity, 0), 0), 0);
			return { w, orders: os.length, pcs };
		})
	);
	let byStatus = $derived(
		Object.entries(
			rows.reduce<Record<string, number>>((a, o) => {
				a[o.status_name || '?'] = (a[o.status_name || '?'] ?? 0) + 1;
				return a;
			}, {})
		)
	);
	function statusTag(o: Order): string {
		if (cancelled(o)) return 'tag-neutral';
		if ((o.status ?? 0) >= 30) return 'tag-green';
		if ((o.status ?? 0) === 0) return 'tag-amber';
		return 'tag-accent';
	}
</script>

<svelte:head>
	<title>{t('Temu 订单 — Temu 管理', 'Temu orders — Temu management')}</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}

<div class="grid-cards" style="grid-template-columns:repeat(auto-fit,minmax(170px,1fr));margin-bottom:var(--space-4)">
	<div class="card" style="padding:var(--space-3)">
		<div class="card-kicker">{t(`近 ${days} 天订单（不含取消）`, `Orders, last ${days} days (excl. cancelled)`)}</div>
		<div style="font-size:24px;font-weight:600">{n(live.length)}</div>
	</div>
	{#each perWarehouse as p}
		<div class="card" style="padding:var(--space-3)">
			<div class="card-kicker">{p.w}</div>
			<div style="font-size:24px;font-weight:600">{n(p.orders)} <span class="small text-muted">{t('单', 'orders')} · {n(p.pcs)} {t('件', 'pcs')}</span></div>
		</div>
	{/each}
</div>

<div class="toolbar">
	<span class="seg" role="radiogroup" aria-label={t('时间', 'Period')}>
		{#each [7, 30, 90] as d}
			<label class="seg-opt"><input type="radio" name="days" checked={days === d} onchange={() => ((days = d), load())} />{t(`近 ${d} 天`, `${d} days`)}</label>
		{/each}
	</span>
	<label class="field">
		{t('发货仓', 'Warehouse')}
		<select class="input" bind:value={warehouse}>
			<option value="">{t('全部', 'All')}</option>
			{#each warehouses as w}<option value={w}>{w}</option>{/each}
		</select>
	</label>
	<input class="input" style="width:260px" placeholder={t('订单号 / Temu SKU ID / SKU / 商品名', 'Order / Temu SKU ID / SKU / item')} bind:value={search} />
	<span class="text-muted small">
		{t(`${rows.length} 张`, `${rows.length} orders`)}{#each byStatus as [s, c]} · {s} {c}{/each}
	</span>
</div>

{#if loading && !orders.length}
	<div class="text-muted" style="padding:40px 0;text-align:center">{t('加载中…', 'Loading…')}</div>
{:else if !orders.length}
	<div class="card" style="text-align:center;padding:var(--space-6)">
		{t('这段时间没有订单。订单在“刷新全部数据”时从 my168 读取。', 'No orders in this period. Orders are read from my168 on "Refresh all data".')}
	</div>
{:else}
	<div class="table-card table-wrap" style="opacity:{loading ? 0.55 : 1}">
		<table class="table" style="min-width:1000px">
			<thead>
				<tr>
					<th>{t('订单号', 'Order')}</th><th>{t('下单', 'Created')}</th><th>{t('发货仓', 'Warehouse')}</th><th>{t('状态', 'Status')}</th>
					<th>Listing</th><th class="num">{t('数量', 'Qty')}</th><th>{t('实际发出的 SKU', 'SKUs shipped')}</th>
				</tr>
			</thead>
			<tbody>
				{#each rows as o (o.id)}
					{#each o.lines.length ? o.lines : [null] as line, i}
						<tr class:muted-row={cancelled(o)} style="vertical-align:top">
							{#if i === 0}
								<td rowspan={Math.max(1, o.lines.length)} class="nowrap"><span class="so">{o.number}</span><div class="text-muted small">{o.shop}</div></td>
								<td rowspan={Math.max(1, o.lines.length)} class="nowrap">{when(o.created_at)}</td>
								<td rowspan={Math.max(1, o.lines.length)}>{o.warehouse}</td>
								<td rowspan={Math.max(1, o.lines.length)} class="nowrap"><span class="tag {statusTag(o)}">{o.status_name}</span></td>
							{/if}
							{#if line}
								{@const l = listingByTemu.get(line.shop_sku)}
								<td style="min-width:240px">
									{#if l}<div>#{l.listing_no} {l.name}</div>{:else}<div>{line.shop_name}</div><span class="tag tag-amber">{t('表格里没有', 'Not in sheet')}</span>{/if}
									<div class="text-muted small">{line.shop_sku}</div>
								</td>
								<td class="num">{n(line.quantity)}</td>
								<td class="small">
									{#each line.items as it}
										<div style="display:flex;gap:6px;align-items:center;margin-bottom:3px">
											<Thumb src={picture(it.product_number)} alt={it.product_number} size={28} />
											<span><span class="so">{it.product_number}</span> × {n(it.quantity)}</span>
										</div>
									{/each}
								</td>
							{:else}
								<td colspan="3" class="text-muted small">{t('明细还没读到', 'Lines not read yet')}</td>
							{/if}
						</tr>
					{/each}
				{/each}
			</tbody>
		</table>
	</div>
{/if}
<p class="text-muted small">
	{t(
		'订单来自 my168 线上订单（时间已换算成本地时间）。每行一个 listing（按 Temu SKU ID 对到表格），右边是这单实际从仓库发出的 SKU 和件数。已发货的订单读一次后不再重读。',
		'Orders come from my168 online orders (times in local time). Each line is a listing (matched to the sheet by Temu SKU ID); on the right, the SKUs and pieces that order actually ships. Shipped orders are read once and not again.'
	)}
</p>
