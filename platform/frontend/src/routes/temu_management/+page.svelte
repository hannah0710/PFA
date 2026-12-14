<script lang="ts">
	import { tm, n, q, statusLabel, statusTag } from '$lib/temu_management/state.svelte';
	import Thumb from '$lib/temu_management/Thumb.svelte';
	import { t } from '$lib/i18n.svelte';
	import type { SkuRow, Region } from '$lib/api/temu_management';

	type Show = 'action' | 'selling' | 'all' | 'missing' | 'inactive';
	let show = $state<Show>('action');
	let search = $state('');
	let open = $state<string | null>(null);

	let r = $derived(tm.result!);
	let shows = $derived<[Show, string][]>([
		['action', t('需要处理', 'Needs action')],
		['selling', t('有销量', 'Selling')],
		['all', t('全部', 'All')],
		['missing', t('my168 无库存记录', 'No stock on my168')],
		['inactive', t('listing 已下架', 'Listings not live')]
	]);
	const ACTION = new Set(['purchase', 'transfer', 'to_retail']);
	const sold30 = (s: SkuRow) => s.sales['30'].NJ + s.sales['30'].CA;

	function matches(s: SkuRow, text: string): boolean {
		if (!text) return true;
		const want = text.trim().toUpperCase();
		return s.sku.includes(want) || s.name.toUpperCase().includes(want) || s.brand.toUpperCase().includes(want);
	}

	let rows = $derived(
		r.skus.filter((s) => {
			if (!matches(s, search)) return false;
			if (show === 'action') return ACTION.has(s.status);
			if (show === 'selling') return sold30(s) > 0;
			if (show === 'missing') return s.status === 'missing';
			if (show === 'inactive') return s.status === 'inactive';
			return true;
		})
	);
	let regions = $derived(r.regions as Region[]);
	let byId = $derived(new Map(r.listings.map((l) => [l.id, l])));

	function cover(v: number | null): string {
		if (v === null) return '—';
		return v > 365 ? '365+' : n(v, v < 10 ? 1 : 0);
	}
	const low = (v: number | null) => v !== null && v < Number(r.settings.low_days ?? 14);
</script>

<svelte:head>
	<title>{t('库存与补货 — Temu 管理', 'Stock — Temu management')}</title>
</svelte:head>

{#if !r.pull}
	<div class="card" style="text-align:center;padding:var(--space-6);margin-bottom:var(--space-4)">
		<p style="margin:0">{t('表格已读取，还没有从 my168 拉过库存和订单。点右上角“刷新全部数据”，会弹出 Chrome 登录 my168.com。', 'The sheet is read but nothing has been pulled from my168 yet. Click "Refresh all data" (top right); a Chrome window opens to sign in to my168.com.')}</p>
	</div>
{/if}

<div class="grid-cards" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin-bottom:var(--space-4)">
	{#each ['purchase', 'transfer', 'to_retail', 'ok', 'missing'] as const as k}
		<div class="card" style="padding:var(--space-3)">
			<div class="card-kicker">{statusLabel(k)}</div>
			<div style="font-size:24px;font-weight:600">{r.counts[k] ?? 0}</div>
		</div>
	{/each}
</div>

{#if r.unknown_listings.length}
	<div class="banner">
		{t('这些 Temu 商品近 30 天有订单，但表格里没有对应 Temu SKU ID 的 listing：', 'These Temu items had orders in the last 30 days but no listing in the sheet has their Temu SKU ID: ')}
		{#each r.unknown_listings.slice(0, 8) as u, i}{i ? '；' : ''}<span class="so">{u.temu_sku_id}</span> {u.name} ({n(u.sold_30)}){/each}{#if r.unknown_listings.length > 8} …{/if}
	</div>
{/if}

<div class="toolbar">
	<span class="seg" role="radiogroup" aria-label={t('范围', 'Scope')}>
		{#each shows as [k, label]}
			<label class="seg-opt"><input type="radio" name="show" checked={show === k} onchange={() => (show = k)} />{label}</label>
		{/each}
	</span>
	<input class="input" style="width:220px" placeholder={t('SKU / 品名 / 品牌', 'SKU / name / brand')} bind:value={search} />
	<span class="text-muted small">{t(`${rows.length} 个 SKU`, `${rows.length} SKUs`)}</span>
</div>

<div class="table-card table-wrap">
	<table class="table" style="min-width:1300px">
		<thead>
			<tr>
				<th rowspan="2">SKU</th>
				<th rowspan="2">{t('状态', 'Status')}</th>
				{#each regions as region}
					<th colspan="6" style="text-align:center;border-left:1px solid var(--color-divider)">{region}</th>
				{/each}
				<th rowspan="2">{t('建议', 'Suggestion')}</th>
			</tr>
			<tr>
				{#each regions as _}
					<th class="num" style="border-left:1px solid var(--color-divider)" title={t('Temu 订单从这个区域发出的件数', 'Pieces shipped from this region on Temu orders')}>{t('7天售', 'Sold 7d')}</th>
					<th class="num">{t('30天售', 'Sold 30d')}</th>
					<th class="num">{t('电商可用', 'Retail avail.')}</th>
					<th class="num">{t('待收货', 'Wait receive')}</th>
					<th class="num">{t('批发可用', 'Wholesale avail.')}</th>
					<th class="num" title={t('电商可用 ÷ 日均销量', 'Retail available ÷ daily sales')}>{t('可卖天数', 'Cover days')}</th>
				{/each}
			</tr>
		</thead>
		<tbody>
			{#each rows as s (s.sku)}
				<tr style="cursor:pointer;vertical-align:top" class:muted-row={!s.found || s.status === 'inactive'} onclick={() => (open = open === s.sku ? null : s.sku)}>
					<td style="min-width:240px">
						<div style="display:flex;gap:8px;align-items:flex-start">
							<Thumb src={s.image} alt={s.sku} />
							<div>
								<div class="so">{s.sku}</div>
								<div class="text-muted small">{s.name}</div>
							</div>
						</div>
					</td>
					<td class="nowrap"><span class="tag {statusTag(s.status)}">{statusLabel(s.status)}</span></td>
					{#each regions as region}
						{@const c = s.regions?.[region]}
						<td class="num" style="border-left:1px solid var(--color-divider)">{q(s.sales['7'][region])}</td>
						<td class="num">{q(s.sales['30'][region])}</td>
						<td class="num">{q(c?.retail_available)}</td>
						<td class="num">{q(c?.wait_receive)}</td>
						<td class="num">{q(c?.wholesale_available)}</td>
						<td class="num" style={low(s.cover_days[region]) ? 'color:var(--color-danger, #b42318);font-weight:600' : ''}>{cover(s.cover_days[region])}</td>
					{/each}
					<td class="small" style="min-width:220px">
						{#each s.actions as a}<div>{a.text}</div>{/each}
					</td>
				</tr>
				{#if open === s.sku}
					<tr>
						<td colspan={3 + regions.length * 6}>
							<div style="display:flex;gap:var(--space-6);flex-wrap:wrap;padding:var(--space-2) 0">
								<div>
									<div class="card-kicker">{t('my168 分仓明细（件）', 'my168 by warehouse (pcs)')}</div>
									{#if Object.keys(s.warehouses).length}
										<table class="table small">
											<thead>
												<tr>
													<th>{t('仓库', 'Warehouse')}</th><th class="num">{t('电商可用', 'Retail available')}</th><th class="num">{t('待收货', 'Wait receive')}</th><th class="num">{t('出库中', 'Outbounding')}</th><th class="num">{t('异常', 'Abnormal')}</th><th class="num">{t('批发可用', 'Wholesale available')}</th><th class="num">{t('批发锁定', 'Wholesale locked')}</th>
												</tr>
											</thead>
											<tbody>
												{#each r.warehouses.filter((w) => s.warehouses[w]) as w}
													{@const c = s.warehouses[w]}
													<tr>
														<td>{w}</td><td class="num">{n(c.retail_available)}</td><td class="num">{n(c.wait_receive)}</td><td class="num">{n(c.outbounding)}</td><td class="num">{n(c.abnormal)}</td><td class="num">{n(c.wholesale_available)}</td><td class="num">{n(c.wholesale_locked)}</td>
													</tr>
												{/each}
											</tbody>
										</table>
										<div class="text-muted small">
											{t('my168 SKU：', 'my168 SKUs: ')}{s.retail_skus.join(', ')}{#if s.case_rate}{t(` · 每箱 ${s.case_rate} 件`, ` · ${s.case_rate} pcs/case`)}{/if}
											{#each regions as region}{t(` · ${region} 日均 ${n(s.daily[region], 1)} 件`, ` · ${region} ${n(s.daily[region], 1)} pcs/day`)}{/each}
										</div>
									{:else}
										<div class="text-muted small">{t('my168 线上库存里没有这个 SKU（还没建电商 SKU，或各仓都是 0）。', 'my168 online stock does not list this SKU (no retail SKU yet, or zero in every warehouse).')}</div>
									{/if}
								</div>
								<Thumb src={s.image} alt={s.sku} size={160} />
								<div style="max-width:440px">
									<div class="card-kicker">{t(`用到它的 listing（${s.listings.length}，在售 ${s.alive_listings}）`, `Listings using it (${s.listings.length}, ${s.alive_listings} live)`)}</div>
									{#each s.listings as id}
										{@const l = byId.get(id)}
										<div class="small" class:text-muted={!l?.alive}>
											#{l?.listing_no} {l?.name}
											{#if l}<span class="text-muted">· {t('30天售', 'sold 30d')} {n(l.sold['30'])} · NJ {n(l.capacity.NJ.retail)} / CA {n(l.capacity.CA.retail)}</span>{/if}
										</div>
									{/each}
								</div>
							</div>
						</td>
					</tr>
				{/if}
			{/each}
		</tbody>
	</table>
</div>
<p class="text-muted small">
	{t(
		'库存来自 my168 线上库存（NJ = Heller）。销量 = my168 上 Temu 订单从该区域仓发出的件数（混装按实际 SKU 拆开，取消的不算）。建议按设置里的目标天数算，只针对有在售 listing 的 SKU，仅供参考。',
		'Stock is my168 online stock (NJ = Heller). Sales = pieces shipped from that region on my168 Temu orders (mix sets split into their SKUs, cancelled orders left out). Suggestions use the target days in Settings, cover only SKUs with a live listing, and are for reference.'
	)}
</p>
