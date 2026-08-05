<script lang="ts">
	import type { Product } from '$lib/types';
	import { formatCurrency, formatNumber } from '$lib/utils';
	import { productImageUrl } from '$lib/api';

	let { products }: { products: Product[] } = $props();

	type SortKey = 'sku' | 'us_stock' | 'us_value' | 'cn_stock' | 'cn_value' | 'total_value' | 'change';
	let sortKey: SortKey = $state('sku');
	let sortAsc = $state(true);

	function totalValue(p: Product): number {
		const s = p.latest_snapshot;
		if (!s) return 0;
		return (s.us_stock_value ?? 0) + (s.china_stock_value ?? 0);
	}

	function changeRatio(p: Product): number | null {
		const s = p.latest_snapshot;
		const prev = p.previous_snapshot;
		if (!s || !prev) return null;
		const curr = (s.us_stock_value ?? 0) + (s.china_stock_value ?? 0);
		const old = (prev.us_stock_value ?? 0) + (prev.china_stock_value ?? 0);
		if (old === 0) return null;
		return ((curr - old) / old) * 100;
	}

	function formatChange(ratio: number | null): string {
		if (ratio === null) return '—';
		const sign = ratio >= 0 ? '+' : '';
		return `${sign}${ratio.toFixed(1)}%`;
	}

	function changeColor(ratio: number | null): string {
		if (ratio === null) return 'inherit';
		if (ratio < 0) return 'var(--color-success, #16a34a)';
		if (ratio > 0) return 'var(--color-danger, #dc2626)';
		return 'inherit';
	}

	let sorted = $derived.by(() => {
		const copy = [...products];
		copy.sort((a, b) => {
			let va: number | string = 0, vb: number | string = 0;
			const sa = a.latest_snapshot, sb = b.latest_snapshot;
			switch (sortKey) {
				case 'sku': va = a.sku; vb = b.sku; break;
				case 'us_stock': va = sa?.us_stock ?? 0; vb = sb?.us_stock ?? 0; break;
				case 'us_value': va = sa?.us_stock_value ?? 0; vb = sb?.us_stock_value ?? 0; break;
				case 'cn_stock': va = sa?.china_stock ?? 0; vb = sb?.china_stock ?? 0; break;
				case 'cn_value': va = sa?.china_stock_value ?? 0; vb = sb?.china_stock_value ?? 0; break;
				case 'total_value': va = totalValue(a); vb = totalValue(b); break;
				case 'change': va = changeRatio(a) ?? -Infinity; vb = changeRatio(b) ?? -Infinity; break;
			}
			if (typeof va === 'string') return sortAsc ? va.localeCompare(vb as string) : (vb as string).localeCompare(va);
			return sortAsc ? (va as number) - (vb as number) : (vb as number) - (va as number);
		});
		return copy;
	});

	function toggleSort(key: SortKey) {
		if (sortKey === key) { sortAsc = !sortAsc; }
		else { sortKey = key; sortAsc = key === 'sku'; }
	}

	function sortIcon(key: SortKey): string {
		if (sortKey !== key) return '';
		return sortAsc ? ' ▲' : ' ▼';
	}
</script>

<div class="table-card">
	<div style="overflow-x:auto">
		<table class="table">
			<thead>
				<tr>
					<th>Img</th>
					<th style="cursor:pointer;user-select:none" onclick={() => toggleSort('sku')}>
						SKU{sortIcon('sku')}
					</th>
					<th style="text-align:right;cursor:pointer;user-select:none" onclick={() => toggleSort('us_stock')}>
						US Stock{sortIcon('us_stock')}
					</th>
					<th style="text-align:right;cursor:pointer;user-select:none" onclick={() => toggleSort('us_value')}>
						US Value{sortIcon('us_value')}
					</th>
					<th style="text-align:right;cursor:pointer;user-select:none" onclick={() => toggleSort('cn_stock')}>
						CN Stock{sortIcon('cn_stock')}
					</th>
					<th style="text-align:right;cursor:pointer;user-select:none" onclick={() => toggleSort('cn_value')}>
						CN Value{sortIcon('cn_value')}
					</th>
					<th style="text-align:right;cursor:pointer;user-select:none" onclick={() => toggleSort('total_value')}>
						Total Value{sortIcon('total_value')}
					</th>
					<th style="text-align:right;cursor:pointer;user-select:none" onclick={() => toggleSort('change')}>
						Change{sortIcon('change')}
					</th>
					<th>Tag</th>
				</tr>
			</thead>
			<tbody>
				{#each sorted as product (product.id)}
					{@const s = product.latest_snapshot}
					{@const change = changeRatio(product)}
					<tr>
						<td>
							{#if product.image_filename}
								<div class="plate" style="width:34px;height:34px;display:flex;align-items:center;justify-content:center;overflow:hidden">
									<img src={productImageUrl(product.sku)} alt={product.sku} style="width:100%;height:100%;object-fit:contain" loading="lazy" />
								</div>
							{:else}
								<div class="plate" style="width:34px;height:34px;display:flex;align-items:center;justify-content:center;background:var(--color-neutral-300);font-size:10px;color:var(--color-neutral-700);font-family:var(--font-heading)">{product.sku.slice(-2)}</div>
							{/if}
						</td>
						<td>
							<a href="/products/{product.sku}">{product.sku}</a>
						</td>
						<td style="text-align:right">{formatNumber(s?.us_stock)}</td>
						<td style="text-align:right">{formatCurrency(s?.us_stock_value)}</td>
						<td style="text-align:right">{formatNumber(s?.china_stock)}</td>
						<td style="text-align:right">{formatCurrency(s?.china_stock_value)}</td>
						<td style="text-align:right;font-weight:600">{formatCurrency((s?.us_stock_value ?? 0) + (s?.china_stock_value ?? 0))}</td>
						<td style="text-align:right;font-weight:500;color:{changeColor(change)}">{formatChange(change)}</td>
						<td>
							{#if product.is_brooklyn}
								<span class="tag tag-accent">Brooklyn Office Only</span>
							{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
</div>
