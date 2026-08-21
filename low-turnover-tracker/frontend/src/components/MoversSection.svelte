<script lang="ts">
	import type { Product } from '$lib/types';
	import { base } from '$app/paths';
	import { changeSinceBaseline, formatPct } from '$lib/utils';
	import { t } from '$lib/i18n.svelte';

	let { products }: { products: Product[] } = $props();

	type Ranked = { product: Product; change: number };

	let ranked = $derived.by(() => {
		const withChange: Ranked[] = products
			.map((p) => ({ product: p, change: changeSinceBaseline(p) }))
			.filter((x): x is Ranked => x.change !== null);
		// Top Movers = biggest drop since baseline (most negative first).
		const top = [...withChange].sort((a, b) => a.change - b.change).slice(0, 5);
		// Slow Movers = stalled or grew since baseline (least negative / most positive first).
		const slow = [...withChange].sort((a, b) => b.change - a.change).slice(0, 5);
		return { top, slow };
	});

	function changeColor(ratio: number): string {
		if (ratio < 0) return 'var(--color-success, #16a34a)';
		if (ratio > 0) return 'var(--color-danger, #dc2626)';
		return 'inherit';
	}
</script>

{#snippet moverList(items: Ranked[])}
	{#if items.length === 0}
		<p class="text-muted" style="font-size:12px;margin:8px 0 0">{t('movers_no_data')}</p>
	{:else}
		<ol style="list-style:none;margin:8px 0 0;padding:0;display:flex;flex-direction:column;gap:6px">
			{#each items as { product, change } (product.id)}
				<li style="display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:13px">
					<a href="{base}/products/{product.sku}">{product.sku}</a>
					<span style="font-weight:600;color:{changeColor(change)};white-space:nowrap">{formatPct(change)}</span>
				</li>
			{/each}
		</ol>
	{/if}
{/snippet}

<div class="card elev-sm">
	<div class="card-kicker">{t('movers_section_title')}</div>
	<div style="display:grid;grid-template-columns:1fr 1fr;gap:var(--space-4);margin-top:var(--space-2)">
		<div>
			<div style="font-family:var(--font-heading);font-weight:600;font-size:15px">{t('top_movers_title')}</div>
			<p class="text-muted" style="font-size:11px;margin:2px 0 0">{t('top_movers_subtitle')}</p>
			{@render moverList(ranked.top)}
		</div>
		<div>
			<div style="font-family:var(--font-heading);font-weight:600;font-size:15px">{t('slow_movers_title')}</div>
			<p class="text-muted" style="font-size:11px;margin:2px 0 0">{t('slow_movers_subtitle')}</p>
			{@render moverList(ranked.slow)}
		</div>
	</div>
</div>
