<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { rs, init, startFetch, changed } from '$lib/restock/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let { children } = $props();

	let tabs = $derived([
		{ href: '/restock', label: t('概览', 'Overview') },
		{ href: '/restock/actions', label: t('操作清单', 'Actions') },
		{ href: '/restock/attention', label: t('需要关注', 'Attention') },
		{ href: '/restock/settings', label: t('参数设置', 'Settings') },
		{ href: '/restock/history', label: t('历史', 'History') }
	]);
	// Which job just finished, whichever language its label was worded in.
	let jobKind = $derived(
		/^(刷新|Refresh)/.test(rs.job?.label ?? '') ? 'pending' : /^(查找|Find)/.test(rs.job?.label ?? '') ? 'release' : 'pull'
	);

	onMount(init);

	let pct = $derived(rs.job && rs.job.total ? Math.round((rs.job.done / rs.job.total) * 100) : 0);
	let noData = $derived(rs.ready && !rs.meta?.days.length);
</script>

<div class="page-head" style="margin-bottom:var(--space-3)">
	<div>
		<h1>{t('补货建议', 'Restock')}</h1>
		<p class="text-muted" style="margin:0">{t('锁货、转电商仓、释放、异地调拨 · 建议，仅供参考', 'Lock stock, transfer to e-com, release, cross-region · suggestions, for reference only')}</p>
	</div>
	<div style="display:flex;align-items:center;gap:var(--space-3);flex-wrap:wrap">
		{#if rs.meta?.days.length}
			<label class="field" style="display:inline-flex;align-items:center;gap:6px;font-size:13px">
				{t('数据日期', 'Data date')}
				<select class="input" value={rs.day ?? rs.meta.days[0]} onchange={(e) => { rs.day = e.currentTarget.value; changed(); }}>
					{#each rs.meta.days as d}<option value={d}>{d}</option>{/each}
				</select>
			</label>
		{/if}
		{#if rs.job?.status === 'running'}
			<span class="small" style="max-width:260px">{rs.job.stage}{rs.job.total ? ` ${rs.job.done}/${rs.job.total}` : ''}</span>
			{#if rs.job.total}<div class="progress"><div style="width:{pct}%"></div></div>{/if}
		{/if}
		<button class="btn" disabled={rs.job?.status === 'running'} onclick={startFetch}>{t('拉取最新数据', 'Pull latest data')}</button>
	</div>
</div>

{#if rs.job?.status === 'failed'}
	<div class="banner error">{t('拉取失败：', 'Pull failed: ')}{rs.job.message}</div>
{:else if rs.job?.status === 'done'}
	<div class="banner ok">{jobKind === 'pending' ? t('待审核订单已刷新。', 'Wait Auditing orders refreshed.') : jobKind === 'release' ? t('释放订单已查好。', 'Release orders looked up.') : t(`已拉取 ${rs.job.result} 的数据。`, `Pulled the data for ${rs.job.result}.`)}{rs.job.message ? ` ${rs.job.message}` : ''}</div>
{:else if rs.job?.status === 'running' && /^(登录|Logging in)/.test(rs.job.stage)}
	<div class="banner">{t('如果弹出了 Chrome 登录窗口，请在那里登录（含验证码）。登录后会自动开始拉取。', 'If a Chrome login window opened, sign in there (including the verification code). The pull starts by itself after login.')}</div>
{/if}
{#if rs.error}<div class="banner error">{rs.error}</div>{/if}

<nav class="subnav">
	{#each tabs as tab}
		<a href={tab.href} aria-current={page.url.pathname === tab.href ? 'page' : undefined}>{tab.label}</a>
	{/each}
</nav>

{#if noData && page.url.pathname !== '/restock/settings'}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0 0 var(--space-3)">{t('还没有数据。', 'No data yet.')}</p>
		<button class="btn" disabled={rs.job?.status === 'running'} onclick={startFetch}>{t('拉取最新数据', 'Pull latest data')}</button>
		<p class="text-muted small" style="margin-top:var(--space-3)">{t('会弹出 Chrome 登录窗口；登录后自动拉取并计算。', 'A Chrome login window opens; after signing in it pulls and computes by itself.')}</p>
	</div>
{:else if rs.ready}
	{@render children()}
{/if}
