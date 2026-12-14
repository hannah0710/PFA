<script lang="ts">
	import { tm, n, q, statusLabel, statusTag } from '$lib/temu_management/state.svelte';
	import { t } from '$lib/i18n.svelte';
	import type { Cell, SkuRow, Region } from '$lib/api/temu_management';

	type Show = 'action' | 'all' | 'missing' | 'inactive';
	let show = $state<Show>('action');
	let search = $state('');
	let open = $state<string | null>(null);

	let r = $derived(tm.result!);
	let shows = $derived<[Show, string][]>([
		['action', t('需要处理', 'Needs action')],
		['all', t('全部', 'All')],
		['missing', t('报表无此 SKU', 'Not in report')],
		['inactive', t('listing 已下架', 'Listings not live')]
	]);
	const ACTION = new Set(['purchase', 'transfer', 'to_retail', 'incoming']);

	function matches(s: SkuRow, text: string): boolean {
		if (!text) return true;
		const want = text.trim().toUpperCase();
		return s.sku.includes(want) || s.name.toUpperCase().includes(want) || s.brand.toUpperCase().includes(want);
	}

	let rows = $derived(
		r.skus.filter((s) => {
			if (!matches(s, search)) return false;
			if (show === 'action') return ACTION.has(s.status);
			if (show === 'missing') return s.status === 'missing';
			if (show === 'inactive') return s.status === 'inactive';
			return true;
		})
	);
	let regions = $derived(r.regions as Region[]);
	let listingName = $derived(new Map(r.listings.map((l) => [l.listing_no, l])));

	const cell = (s: SkuRow, region: Region): Cell | null => s.regions?.[region] ?? null;
	function cover(v: number | null): string {
		if (v === null) return '—';
		return v > 365 ? '365+' : n(v, v < 10 ? 1 : 0);
	}
</script>

<svelte:head>
	<title>{t('库存与补货 — Temu 管理', 'Stock — Temu management')}</title>
</svelte:head>

{#if !r.pull}
	<div class="card" style="text-align:center;padding:var(--space-6);margin-bottom:var(--space-4)">
		<p style="margin:0">{t('目录已导入，还没有拉过库存。点右上角“拉取最新库存”，会弹出 Chrome 登录 biz.pfa.com。', 'The catalog is imported but no stock has been pulled yet. Click "Pull latest stock" (top right); a Chrome window opens to sign in to biz.pfa.com.')}</p>
	</div>
{/if}

<div class="grid-cards" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr));margin-bottom:var(--space-4)">
	{#each ['purchase', 'transfer', 'to_retail', 'incoming', 'ok', 'missing'] as const as k}
		<div class="card" style="padding:var(--space-3)">
			<div class="card-kicker">{statusLabel(k)}</div>
			<div style="font-size:24px;font-weight:600">{r.counts[k] ?? 0}</div>
		</div>
	{/each}
</div>

<div class="toolbar">
	<span class="seg" role="radiogroup" aria-label={t('范围', 'Scope')}>
		{#each shows as [k, label]}
			<label class="seg-opt"><input type="radio" name="show" checked={show === k} onchange={() => (show = k)} />{label}</label>
		{/each}
	</span>
	<input class="input" style="width:240px" placeholder={t('SKU / 品名 / 品牌', 'SKU / name / brand')} bind:value={search} />
	<span class="text-muted small">{t(`${rows.length} 个 SKU`, `${rows.length} SKUs`)}</span>
</div>

<div class="table-card table-wrap">
	<table class="table" style="min-width:1250px">
		<thead>
			<tr>
				<th rowspan="2">SKU</th>
				<th rowspan="2">{t('状态', 'Status')}</th>
				<th rowspan="2" class="num">{t('近7天', '7d sales')}</th>
				<th rowspan="2" class="num">{t('近30天', '30d sales')}</th>
				<th rowspan="2" class="num" title={t('电商现货合计 ÷ 日均销量', 'Total retail on hand ÷ daily sales')}>{t('可卖天数', 'Cover days')}</th>
				{#each regions as region}
					<th colspan="4" style="text-align:center;border-left:1px solid var(--color-divider)">{region}</th>
				{/each}
				<th rowspan="2">{t('建议', 'Suggestion')}</th>
			</tr>
			<tr>
				{#each regions as _}
					<th class="num" style="border-left:1px solid var(--color-divider)">{t('电商现货', 'Retail on hand')}</th>
					<th class="num">{t('电商在途', 'Retail incoming')}</th>
					<th class="num">{t('批发可售', 'Wholesale on hand')}</th>
					<th class="num">{t('批发在途', 'Wholesale incoming')}</th>
				{/each}
			</tr>
		</thead>
		<tbody>
			{#each rows as s (s.sku)}
				<tr style="cursor:pointer;vertical-align:top" class:muted-row={!s.found || s.status === 'inactive'} onclick={() => (open = open === s.sku ? null : s.sku)}>
					<td style="min-width:220px">
						<div class="so">{s.sku}</div>
						<div class="text-muted small">{s.name}</div>
					</td>
					<td class="nowrap"><span class="tag {statusTag(s.status)}">{statusLabel(s.status)}</span></td>
					<td class="num">{q(s.sales?.sale_7)}</td>
					<td class="num">{q(s.sales?.sale_30)}</td>
					<td class="num">{cover(s.cover_days)}</td>
					{#each regions as region}
						{@const c = cell(s, region)}
						<td class="num" style="border-left:1px solid var(--color-divider)">{q(c?.retail_on_hand)}</td>
						<td class="num">{q(c?.retail_incoming)}</td>
						<td class="num">{q(c?.wholesale_on_hand)}</td>
						<td class="num">{q(c?.wholesale_incoming)}</td>
					{/each}
					<td class="small" style="min-width:220px">
						{#each s.actions as a}<div>{a.text}</div>{/each}
					</td>
				</tr>
				{#if open === s.sku}
					<tr>
						<td colspan={6 + regions.length * 4} style="background:var(--color-surface-2, transparent)">
							<div style="display:flex;gap:var(--space-6);flex-wrap:wrap;padding:var(--space-2) 0">
								<div>
									<div class="card-kicker">{t('分仓明细（件）', 'By warehouse (pcs)')}</div>
									{#if Object.keys(s.warehouses).length}
										<table class="table small">
											<thead>
												<tr>
													<th>{t('仓库', 'Warehouse')}</th><th class="num">{t('电商现货', 'Retail on hand')}</th><th class="num">{t('电商订货待收', 'Retail booking incoming')}</th><th class="num">{t('电商调拨待收', 'Retail transfer incoming')}</th>
													<th class="num">{t('批发可售', 'Wholesale on hand')}</th><th class="num">{t('批发在途', 'Wholesale incoming')}</th><th class="num">{t('批发已锁', 'Wholesale locked')}</th><th class="num">{t('在途已锁', 'Incoming locked')}</th>
												</tr>
											</thead>
											<tbody>
												{#each r.warehouses.filter((w) => s.warehouses[w]) as w}
													{@const c = s.warehouses[w]}
													<tr>
														<td>{w}</td><td class="num">{n(c.retail_on_hand)}</td><td class="num">{n(c.retail_booking_incoming)}</td><td class="num">{n(c.retail_transfer_incoming)}</td>
														<td class="num">{n(c.wholesale_on_hand)}</td><td class="num">{n(c.wholesale_incoming)}</td><td class="num">{n(c.wholesale_locked)}</td><td class="num">{n(c.wholesale_locked_expected)}</td>
													</tr>
												{/each}
											</tbody>
										</table>
										<div class="text-muted small">{t('电商 SKU：', 'Retail SKUs: ')}{s.retail_skus.join(', ')}{#if s.sales?.case_rate}{t(` · 每箱 ${s.sales.case_rate} 件`, ` · ${s.sales.case_rate} pcs/case`)}{/if}{t(` · 日均 ${n(s.daily, 1)} 件`, ` · ${n(s.daily, 1)} pcs/day`)}</div>
									{:else}
										<div class="text-muted small">{t('报表里没有这个 SKU（可能没有建电商 SKU）。', 'This SKU is not in the report (it may have no retail SKU).')}</div>
									{/if}
								</div>
								<div style="max-width:420px">
									<div class="card-kicker">{t(`用到它的 listing（${s.listings.length}，在售 ${s.alive_listings}）`, `Listings using it (${s.listings.length}, ${s.alive_listings} live)`)}</div>
									{#each s.listings as no}
										{@const l = listingName.get(no)}
										<div class="small" class:text-muted={!l?.alive}>
											#{no} {l?.name}
											{#if l}<span class="text-muted">· NJ {n(l.capacity.NJ.retail)} / CA {n(l.capacity.CA.retail)}</span>{/if}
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
		'电商 = 零售（Retail Saleable）；批发可售 = Wholesale Saleable；在途 = 采购/调拨待收。NJ = Ethel + Heller，点一行看分仓。建议按设置里的目标天数和 NJ/CA 分配比例算，只针对有在售 listing 的 SKU，仅供参考。',
		'Retail = Retail Saleable; wholesale on hand = Wholesale Saleable; incoming = awaiting receipt. NJ = Ethel + Heller; click a row for each warehouse. Suggestions use the target days and NJ/CA split in Settings, cover only SKUs with a live listing, and are for reference.'
	)}
</p>
