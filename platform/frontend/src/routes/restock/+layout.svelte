<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { rs, init, startFetch, changed } from '$lib/restock/state.svelte';

	let { children } = $props();

	const tabs = [
		{ href: '/restock', label: '概览' },
		{ href: '/restock/actions', label: '操作清单' },
		{ href: '/restock/attention', label: '需要关注' },
		{ href: '/restock/settings', label: '参数设置' },
		{ href: '/restock/history', label: '历史' }
	];

	onMount(init);

	let pct = $derived(rs.job && rs.job.total ? Math.round((rs.job.done / rs.job.total) * 100) : 0);
	let noData = $derived(rs.ready && !rs.meta?.days.length);
</script>

<div class="page-head" style="margin-bottom:var(--space-3)">
	<div>
		<h1>补货建议</h1>
		<p class="text-muted" style="margin:0">锁货、转电商仓、释放、异地调拨 · 建议，仅供参考</p>
	</div>
	<div style="display:flex;align-items:center;gap:var(--space-3);flex-wrap:wrap">
		{#if rs.meta?.days.length}
			<label class="field" style="display:inline-flex;align-items:center;gap:6px;font-size:13px">
				数据日期
				<select class="input" value={rs.day ?? rs.meta.days[0]} onchange={(e) => { rs.day = e.currentTarget.value; changed(); }}>
					{#each rs.meta.days as d}<option value={d}>{d}</option>{/each}
				</select>
			</label>
		{/if}
		{#if rs.job?.status === 'running'}
			<span class="small" style="max-width:260px">{rs.job.stage}{rs.job.total ? ` ${rs.job.done}/${rs.job.total}` : ''}</span>
			{#if rs.job.total}<div class="progress"><div style="width:{pct}%"></div></div>{/if}
		{/if}
		<button class="btn" disabled={rs.job?.status === 'running'} onclick={startFetch}>拉取最新数据</button>
	</div>
</div>

{#if rs.job?.status === 'failed'}
	<div class="banner error">拉取失败：{rs.job.message}</div>
{:else if rs.job?.status === 'done'}
	<div class="banner ok">{rs.job.label.startsWith('刷新') ? '待审核订单已刷新。' : rs.job.label.startsWith('查找') ? '释放订单已查好。' : `已拉取 ${rs.job.result} 的数据。`}{rs.job.message ? ` ${rs.job.message}` : ''}</div>
{:else if rs.job?.status === 'running' && rs.job.stage.startsWith('登录')}
	<div class="banner">如果弹出了 Chrome 登录窗口，请在那里登录（含验证码）。登录后会自动开始拉取。</div>
{/if}
{#if rs.error}<div class="banner error">{rs.error}</div>{/if}

<nav class="subnav">
	{#each tabs as tab}
		<a href={tab.href} aria-current={page.url.pathname === tab.href ? 'page' : undefined}>{tab.label}</a>
	{/each}
</nav>

{#if noData && page.url.pathname !== '/restock/settings'}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0 0 var(--space-3)">还没有数据。</p>
		<button class="btn" disabled={rs.job?.status === 'running'} onclick={startFetch}>拉取最新数据</button>
		<p class="text-muted small" style="margin-top:var(--space-3)">会弹出 Chrome 登录窗口；登录后自动拉取并计算。</p>
	</div>
{:else if rs.ready}
	{@render children()}
{/if}
