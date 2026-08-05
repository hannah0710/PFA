<script lang="ts">
	import type { Summary } from '$lib/types';
	import { formatCurrency, formatNumber } from '$lib/utils';

	let { summary, segment }: { summary: Summary; segment: string } = $props();

	let skuSubtitle = $derived(
		segment === 'brooklyn'
			? `${summary.total_skus} SKUs tracked`
			: `${summary.total_skus} SKUs total, incl. ${summary.brooklyn_skus} Brooklyn`
	);
</script>

<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:var(--space-3)">
	<div class="card elev-sm">
		<div class="card-kicker">Total SKUs</div>
		<div class="card-title">{formatNumber(summary.total_skus)}</div>
		<p class="card-body">{skuSubtitle}</p>
	</div>

	<div class="card elev-sm">
		<div class="card-kicker">Total Stock Units</div>
		<div class="card-title">{formatNumber(summary.total_stock)}</div>
		<p class="card-body">US {formatNumber(summary.total_us_stock)} &middot; CN {formatNumber(summary.total_china_stock)}</p>
	</div>

	<div class="card elev-sm">
		<div class="card-kicker">Total Stock Value</div>
		<div class="card-title">{formatCurrency(summary.total_value)}</div>
		<p class="card-body">US {formatCurrency(summary.total_us_value)}</p>
	</div>

	<div class="card elev-sm">
		<div class="card-kicker">China Stock Value</div>
		<div class="card-title">{formatCurrency(summary.total_china_value)}</div>
		<p class="card-body">{formatNumber(summary.total_china_stock)} units</p>
	</div>
</div>
