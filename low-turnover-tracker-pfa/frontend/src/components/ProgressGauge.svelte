<script lang="ts">
	import type { GoalProgress } from '$lib/types';
	import { formatCurrency } from '$lib/utils';
	import { t, i18n } from '$lib/i18n.svelte';

	let { progress }: { progress: GoalProgress } = $props();

	// Trust the backend's computation (routers/metrics.py): it deliberately
	// returns 0 — not 100 — when the target isn't below the baseline, so a
	// mis-set target never reads as "goal met".
	let pct = $derived(Math.max(0, Math.min(100, progress.value_reduction_pct)));

	let deadlineLabel = $derived(() => {
		const d = new Date(progress.deadline + 'T00:00:00');
		const locale = i18n.locale === 'zh' ? 'zh-CN' : 'en-US';
		return d.toLocaleDateString(locale, { month: 'short', year: 'numeric' });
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

{#if progress.target_value <= 0}
	<div class="card elev-sm">
		<div class="card-kicker">{t('card_value_reduction_goal')}</div>
		<p class="text-muted" style="margin:var(--space-2) 0 0">{t('goal_not_configured')}</p>
	</div>
{:else}
	<div class="card elev-sm">
		<div class="card-kicker">{t('card_value_reduction_goal')}</div>

		<div style="display:flex;justify-content:space-between;align-items:baseline;margin:var(--space-2) 0 6px">
			<span style="font-size:14px">{t('progress_toward', { target: formatCurrency(progress.target_value) })}</span>
			<span style="font-family:var(--font-heading);font-size:22px;font-weight:600;color:var(--color-accent)">{pct.toFixed(1)}%</span>
		</div>
		<div style="width:100%;height:8px;border-radius:4px;background:var(--color-neutral-200);overflow:hidden">
			<div style="height:100%;border-radius:4px;background:var(--color-accent);width:{pct}%;transition:width 0.3s"></div>
		</div>
		<div style="display:flex;justify-content:space-between;font-size:12px;opacity:0.6;margin-top:8px">
			<span>{t('label_current', { value: formatCurrency(progress.current_value) })}</span>
			<span>{t('label_target', { value: formatCurrency(progress.target_value) })}</span>
		</div>
		<div style="display:flex;justify-content:space-between;font-size:12px;opacity:0.6;margin-top:2px">
			<span>{t('label_started_at', { value: formatCurrency(progress.initial_value) })}</span>
			<span>{t('label_deadline', { date: deadlineLabel() })}<span style="color:var(--color-accent-700);opacity:1">{onTrack() ? t('status_on_track') : t('status_behind_pace')}</span></span>
		</div>
	</div>
{/if}
