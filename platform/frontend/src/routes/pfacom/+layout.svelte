<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { pc, init, load, choose, startFetch, stamp, rangeQuery, type Preset } from '$lib/pfacom/state.svelte';
	import { api } from '$lib/api/pfacom';

	let { children } = $props();

	const tabs = [
		{ href: '/pfacom', label: '总览' },
		{ href: '/pfacom/orders', label: '订单' },
		{ href: '/pfacom/customers', label: '客户与复购' },
		{ href: '/pfacom/fulfillment', label: '履约' },
		{ href: '/pfacom/settings', label: '设置' }
	];
	const presets: { key: Preset; label: string }[] = [
		{ key: 'launch', label: '试运营至今' },
		{ key: 'month', label: '本月' },
		{ key: '30', label: '近 30 天' },
		{ key: '7', label: '近 7 天' },
		{ key: 'custom', label: '自定义' }
	];

	onMount(init);

	let pct = $derived(pc.job && pc.job.total ? Math.round((pc.job.done / pc.job.total) * 100) : 0);
	let waiting = $derived(pc.result ? pc.result.backlog.length + pc.result.unpaid.length : 0);
</script>

<div class="page-head" style="margin-bottom:var(--space-3)">
	<div>
		<h1>PFA.com 订单看板</h1>
		<p class="text-muted" style="margin:0">
			{#if pc.result}
				拉取于 {stamp(pc.result.run.pulled_at)} · PFA.com 共 {pc.result.run.total} 张销售订单 · 日期按 {pc.result.range.timezone}
			{:else}
				每天多少订单、谁下的单、完成和复购、发货快不快
			{/if}
		</p>
	</div>
	<div style="display:flex;align-items:center;gap:var(--space-3);flex-wrap:wrap">
		{#if pc.job && pc.job.status === 'running'}
			<div class="stack small" style="align-items:flex-end">
				<span>{pc.job.stage}{pc.job.total ? ` ${pc.job.done}/${pc.job.total}` : '…'}</span>
				{#if pc.job.total}<div class="progress"><div style="width:{pct}%"></div></div>{/if}
			</div>
		{/if}
		<button class="btn" disabled={pc.job?.status === 'running'} onclick={startFetch}>拉取最新数据</button>
	</div>
</div>

{#if pc.job?.status === 'failed'}
	<div class="banner error">拉取失败：{pc.job.message}</div>
{:else if pc.job?.status === 'done'}
	<div class="banner ok">已拉取并保存。</div>
{:else if pc.job?.status === 'running' && !pc.job.total}
	<div class="banner">
		如果弹出了 Chrome 登录窗口，请在那里登录（含验证码）。拉取时会把账号临时切到 PFA.com 读付款记录，结束后自动切回原来的公司。
	</div>
{/if}

<nav class="subnav">
	{#each tabs as tab}
		<a href={tab.href} aria-current={page.url.pathname === tab.href ? 'page' : undefined}>
			{tab.label}{#if tab.href === '/pfacom/fulfillment' && waiting}<span class="text-muted small"> {waiting}</span>{/if}
		</a>
	{/each}
</nav>

{#if pc.result && page.url.pathname !== '/pfacom/settings'}
	<div class="toolbar">
		<span class="seg" role="radiogroup" aria-label="日期范围">
			{#each presets as p}
				<label class="seg-opt">
					<input type="radio" name="preset" checked={pc.preset === p.key} onchange={() => choose(p.key)} />
					{p.label}
				</label>
			{/each}
		</span>
		{#if pc.preset === 'custom'}
			<label class="field">从 <input class="input" type="date" bind:value={pc.start} onchange={() => load()} /></label>
			<label class="field">到 <input class="input" type="date" bind:value={pc.end} onchange={() => load()} /></label>
		{:else}
			<span class="text-muted">{pc.result.range.start} – {pc.result.range.end} · {pc.result.range.days} 天</span>
		{/if}
		{#if pc.runs.length > 1}
			<label class="field">
				数据
				<select class="input" bind:value={pc.run} onchange={() => load()}>
					<option value={null}>最新</option>
					{#each pc.runs as r}
						<option value={r.id}>{stamp(r.pulled_at)} · {r.orders} 单</option>
					{/each}
				</select>
			</label>
		{/if}
		<span style="margin-left:auto">
			<a class="btn btn-ghost" href={api.exportUrl(rangeQuery())}>导出 Excel</a>
		</span>
	</div>
{/if}

{#if pc.error}
	<div class="banner error">{pc.error}</div>
{/if}
{#each pc.result?.run.warnings ?? [] as w}
	<div class="banner error">这次拉取有一部分没成功：{w}</div>
{/each}

{#if page.url.pathname === '/pfacom/settings'}
	{@render children()}
{:else if pc.empty}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0 0 var(--space-3)">还没有拉过 PFA.com 订单数据。</p>
		<button class="btn" disabled={pc.job?.status === 'running'} onclick={startFetch}>拉取最新数据</button>
		<p class="text-muted small" style="margin-top:var(--space-3)">会弹出 Chrome 登录窗口；登录后不到一分钟（第一次约 1,300 个请求，之后只查没结束的订单）。</p>
	</div>
{:else if !pc.result && pc.loading}
	<div class="text-muted" style="padding:60px 0;text-align:center">加载中…</div>
{:else if pc.result}
	<div style="opacity:{pc.loading ? 0.55 : 1};transition:opacity 0.15s">
		{@render children()}
	</div>
{/if}
