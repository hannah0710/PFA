<script lang="ts">
	import { onMount } from 'svelte';
	import { getProducts } from '$lib/api';
	import type { Product } from '$lib/types';
	import { t } from '$lib/i18n.svelte';
	import ProductTable from '../../components/ProductTable.svelte';

	let products: Product[] = $state([]);
	let loading = $state(true);
	let error: string | null = $state(null);
	let search = $state('');
	let brooklynOnly = $state(false);

	let filtered = $derived.by(() => {
		let list = products;
		if (brooklynOnly) list = list.filter(p => p.is_brooklyn);
		if (search.trim()) {
			const q = search.trim().toLowerCase();
			list = list.filter(p => p.sku.toLowerCase().includes(q));
		}
		return list;
	});

	onMount(async () => {
		try {
			products = await getProducts();
		} catch (e) {
			error = e instanceof Error ? e.message : t('error_load_products');
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head>
	<title>{t('products_title')} — {t('app_subtitle')}</title>
</svelte:head>

<div style="display:flex;align-items:flex-end;justify-content:space-between;gap:var(--space-4);flex-wrap:wrap;margin-bottom:var(--space-4)">
	<div>
		<h1 style="margin-bottom:4px;font-size:28px">{t('products_title')}</h1>
		<p class="text-muted" style="margin:0">{t('products_count', { filtered: filtered.length, total: products.length })}</p>
	</div>
	<div style="display:flex;gap:var(--space-3);align-items:center;flex-wrap:wrap">
		<input
			class="input"
			style="width:200px"
			type="text"
			placeholder={t('search_placeholder')}
			bind:value={search}
		/>
		<div class="seg" role="radiogroup" aria-label="Filter">
			<label class="seg-opt">
				<input type="radio" name="bkfilter" checked={!brooklynOnly} onchange={() => brooklynOnly = false} />
				{t('filter_all')}
			</label>
			<label class="seg-opt">
				<input type="radio" name="bkfilter" checked={brooklynOnly} onchange={() => brooklynOnly = true} />
				{t('filter_brooklyn_only')}
			</label>
		</div>
	</div>
</div>

{#if loading}
	<div style="display:flex;justify-content:center;padding:80px 0">
		<div class="text-muted">{t('loading_products')}</div>
	</div>
{:else if error}
	<div style="background:rgba(220,60,60,0.08);color:#b91c1c;padding:var(--space-4);border-radius:var(--radius-md)">{error}</div>
{:else}
	<ProductTable products={filtered} />
{/if}
