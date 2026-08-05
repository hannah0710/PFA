<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { getProduct } from '$lib/api';
	import { productImageUrl } from '$lib/api';
	import { formatCurrency, formatNumber } from '$lib/utils';
	import type { ProductDetail } from '$lib/types';
	import StockHistory from '../../../components/StockHistory.svelte';

	let product: ProductDetail | null = $state(null);
	let loading = $state(true);
	let error: string | null = $state(null);

	let sku = $derived(page.params.sku);

	onMount(async () => {
		try {
			product = await getProduct(sku);
		} catch (e) {
			error = e instanceof Error ? e.message : 'Product not found';
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head>
	<title>{sku} — Low-Turnover Tracker</title>
</svelte:head>

{#if loading}
	<div style="display:flex;justify-content:center;padding:80px 0">
		<div class="text-muted">Loading product...</div>
	</div>
{:else if error}
	<div>
		<a href="/products" class="btn btn-ghost" style="padding-left:0;margin-bottom:var(--space-3);display:inline-flex">&larr; Back to products</a>
		<div style="background:rgba(220,60,60,0.08);color:#b91c1c;padding:var(--space-4);border-radius:var(--radius-md)">{error}</div>
	</div>
{:else if product}
	{@const s = product.latest_snapshot}
	<div style="display:flex;flex-direction:column;gap:var(--space-4)">
		<a href="/products" class="btn btn-ghost" style="padding-left:0;display:inline-flex;align-self:flex-start">&larr; Back to products</a>

		<div style="display:flex;align-items:center;gap:10px">
			<h1 style="margin:0;font-size:28px">{product.sku}</h1>
			{#if product.is_brooklyn}
				<span class="tag tag-accent">Brooklyn</span>
			{/if}
		</div>

		<div style="display:grid;grid-template-columns:260px 1fr;gap:var(--space-4)">
			<!-- Product image -->
			<div class="card elev-sm" style="display:flex;align-items:center;justify-content:center">
				{#if product.image_filename}
					<div class="plate" style="width:200px;height:200px;display:flex;align-items:center;justify-content:center;overflow:hidden">
						<img src={productImageUrl(product.sku)} alt={product.sku} style="max-height:100%;object-fit:contain" />
					</div>
				{:else}
					<div class="plate" style="width:200px;height:200px;display:flex;align-items:center;justify-content:center;background:var(--color-neutral-300);color:var(--color-neutral-700);font-family:var(--font-heading);font-size:30px">{product.sku}</div>
				{/if}
			</div>

			<!-- Stock data -->
			<div class="card elev-sm">
				<div class="card-kicker">Latest Stock Data</div>
				{#if s}
					<div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--space-3);margin-top:var(--space-2)">
						<div>
							<div style="font-size:11px;text-transform:uppercase;opacity:0.55">US Stock</div>
							<div style="font-family:var(--font-heading);font-size:20px;font-weight:600">{formatNumber(s.us_stock)}</div>
						</div>
						<div>
							<div style="font-size:11px;text-transform:uppercase;opacity:0.55">US Landing Cost</div>
							<div style="font-family:var(--font-heading);font-size:20px;font-weight:600">{formatCurrency(s.us_landing_cost)}</div>
						</div>
						<div>
							<div style="font-size:11px;text-transform:uppercase;opacity:0.55">US Stock Value</div>
							<div style="font-family:var(--font-heading);font-size:20px;font-weight:600;color:var(--color-accent-700)">{formatCurrency(s.us_stock_value)}</div>
						</div>
						<div>
							<div style="font-size:11px;text-transform:uppercase;opacity:0.55">Snapshot Date</div>
							<div style="font-family:var(--font-heading);font-size:20px;font-weight:600">{s.snapshot_date}</div>
						</div>
						<div>
							<div style="font-size:11px;text-transform:uppercase;opacity:0.55">China Stock</div>
							<div style="font-family:var(--font-heading);font-size:20px;font-weight:600">{formatNumber(s.china_stock)}</div>
						</div>
						<div>
							<div style="font-size:11px;text-transform:uppercase;opacity:0.55">China FOB Cost</div>
							<div style="font-family:var(--font-heading);font-size:20px;font-weight:600">{formatCurrency(s.china_fob_cost)}</div>
						</div>
						<div>
							<div style="font-size:11px;text-transform:uppercase;opacity:0.55">China Stock Value</div>
							<div style="font-family:var(--font-heading);font-size:20px;font-weight:600;color:var(--color-accent-700)">{formatCurrency(s.china_stock_value)}</div>
						</div>
						<div>
							<div style="font-size:11px;text-transform:uppercase;opacity:0.55">Total Value</div>
							<div style="font-family:var(--font-heading);font-size:20px;font-weight:600;color:var(--color-accent)">{formatCurrency((s.us_stock_value ?? 0) + (s.china_stock_value ?? 0))}</div>
						</div>
					</div>
				{:else}
					<p class="text-muted">No snapshot data available</p>
				{/if}
			</div>
		</div>

		<!-- Stock history chart -->
		{#if product.snapshots.length > 0}
			<StockHistory snapshots={product.snapshots} sku={product.sku} />
		{/if}
	</div>
{/if}
