<script lang="ts">
	import type { Summary } from '$lib/types';
	import { formatCurrency } from '$lib/utils';

	let { summary }: { summary: Summary } = $props();

	let maxVal = $derived(Math.max(summary.total_us_value, summary.total_china_value, 1));
	let usPct = $derived((summary.total_us_value / maxVal * 100).toFixed(1));
	let cnPct = $derived((summary.total_china_value / maxVal * 100).toFixed(1));
</script>

<div class="card elev-sm">
	<div class="card-kicker">Value Breakdown</div>
	<div style="font-family:var(--font-heading);font-weight:600;font-size:17px;margin-bottom:14px">US vs. China</div>
	<div style="display:grid;gap:var(--space-3)">
		<div>
			<div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px">
				<span>US Stock Value</span>
				<span>{formatCurrency(summary.total_us_value)}</span>
			</div>
			<div style="height:10px;border-radius:4px;background:var(--color-neutral-200)">
				<div style="height:100%;border-radius:4px;background:var(--color-accent);width:{usPct}%;transition:width 0.3s"></div>
			</div>
		</div>
		<div>
			<div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px">
				<span>China Stock Value</span>
				<span>{formatCurrency(summary.total_china_value)}</span>
			</div>
			<div style="height:10px;border-radius:4px;background:var(--color-neutral-200)">
				<div style="height:100%;border-radius:4px;background:var(--color-accent-400);width:{cnPct}%;transition:width 0.3s"></div>
			</div>
		</div>
	</div>
</div>
