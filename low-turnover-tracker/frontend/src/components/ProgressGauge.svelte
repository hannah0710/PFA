<script lang="ts">
	import type { GoalProgress } from '$lib/types';
	import { formatCurrency } from '$lib/utils';

	let { progress }: { progress: GoalProgress } = $props();

	let needed = $derived(progress.initial_value - progress.target_value);
	let achieved = $derived(progress.initial_value - progress.current_value);
	let pct = $derived(needed > 0 ? Math.max(0, Math.min(100, achieved / needed * 100)) : 100);

	let deadlineLabel = $derived(() => {
		const d = new Date(progress.deadline + 'T00:00:00');
		return d.toLocaleDateString('en-US', { month: 'short', year: 'numeric' });
	});

	let onTrack = $derived(() => {
		const now = new Date();
		const start = new Date('2024-01-01');
		const end = new Date(progress.deadline + 'T00:00:00');
		const totalTime = end.getTime() - start.getTime();
		const elapsed = now.getTime() - start.getTime();
		const expectedPct = totalTime > 0 ? (elapsed / totalTime) * 100 : 100;
		return pct >= expectedPct * 0.8;
	});
</script>

<div class="card elev-sm">
	<div class="card-kicker">Value Reduction Goal</div>

	<div style="display:flex;justify-content:space-between;align-items:baseline;margin:var(--space-2) 0 6px">
		<span style="font-size:14px">Progress toward {formatCurrency(progress.target_value)}</span>
		<span style="font-family:var(--font-heading);font-size:22px;font-weight:600;color:var(--color-accent)">{pct.toFixed(1)}%</span>
	</div>
	<div style="width:100%;height:8px;border-radius:4px;background:var(--color-neutral-200);overflow:hidden">
		<div style="height:100%;border-radius:4px;background:var(--color-accent);width:{pct}%;transition:width 0.3s"></div>
	</div>
	<div style="display:flex;justify-content:space-between;font-size:12px;opacity:0.6;margin-top:8px">
		<span>Current: {formatCurrency(progress.current_value)}</span>
		<span>Target: {formatCurrency(progress.target_value)}</span>
	</div>
	<div style="display:flex;justify-content:space-between;font-size:12px;opacity:0.6;margin-top:2px">
		<span>Started at: {formatCurrency(progress.initial_value)}</span>
		<span>Deadline: by {deadlineLabel()} &middot; <span style="color:var(--color-accent-700);opacity:1">{onTrack() ? 'On track' : 'Behind pace'}</span></span>
	</div>
</div>
