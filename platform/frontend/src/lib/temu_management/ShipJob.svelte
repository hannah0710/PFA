<script lang="ts">
	// The progress and outcome of the job a shipping page started.
	import { ship } from '$lib/temu_management/shipping.svelte';
	import { t } from '$lib/i18n.svelte';

	let pct = $derived(ship.job && ship.job.total ? Math.round((ship.job.done / ship.job.total) * 100) : 0);
</script>

{#if ship.job?.status === 'running'}
	<div class="banner">
		<div class="stack small">
			<span>{ship.job.stage || ship.job.label}{ship.job.total ? ` ${ship.job.done}/${ship.job.total}` : '…'}</span>
			{#if ship.job.total}<div class="progress"><div style="width:{pct}%"></div></div>{/if}
			{#if /登录|sign in/i.test(ship.job.stage)}
				<span>{t('如果弹出了 Chrome 登录窗口（可能在其他窗口后面），请在那里登录 my168（含验证码）。', 'If a Chrome login window opened (it may be behind other windows), sign in to my168 there (including the verification code).')}</span>
			{/if}
		</div>
	</div>
{:else if ship.job?.status === 'failed'}
	<div class="banner error">{ship.job.label}{t('失败：', ' failed: ')}{ship.job.message}</div>
{:else if ship.job?.status === 'done'}
	<div class="banner ok">{ship.job.label}{t(' 已完成。', ' done.')}</div>
{/if}
{#if ship.error}<div class="banner error">{ship.error}</div>{/if}
