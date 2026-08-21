<script lang="ts">
	import type { Summary } from '$lib/types';
	import { formatCurrency, formatNumber } from '$lib/utils';
	import { t } from '$lib/i18n.svelte';

	let { summary, segment }: { summary: Summary; segment: string } = $props();

	let skuSubtitle = $derived(
		segment === 'brooklyn'
			? t('skus_tracked', { n: summary.total_skus })
			: t('skus_total_incl_brooklyn', { n: summary.total_skus, b: summary.brooklyn_skus })
	);
</script>

<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:var(--space-3)">
	<div class="card elev-sm">
		<div class="card-kicker">{t('card_total_skus')}</div>
		<div class="card-title">{formatNumber(summary.total_skus)}</div>
		<p class="card-body">{skuSubtitle}</p>
	</div>

	<div class="card elev-sm">
		<div class="card-kicker">{t('card_total_stock_units')}</div>
		<div class="card-title">{formatNumber(summary.total_stock)}</div>
		<p class="card-body">{t('us_origin_line', { us: formatNumber(summary.total_us_stock), origin: formatNumber(summary.total_china_stock) })}</p>
	</div>

	<div class="card elev-sm">
		<div class="card-kicker">{t('card_total_stock_value')}</div>
		<div class="card-title">{formatCurrency(summary.total_value)}</div>
		<p class="card-body">{t('us_origin_line', { us: formatCurrency(summary.total_us_value), origin: formatCurrency(summary.total_china_value) })}</p>
	</div>
</div>
