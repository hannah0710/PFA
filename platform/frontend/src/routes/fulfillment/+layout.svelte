<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { ff, init, load, savePrefs, startFetch, stamp } from '$lib/fulfillment/state.svelte';
	import { api } from '$lib/api/fulfillment';

	let { children } = $props();

	const tabs = [
		{ href: '/fulfillment', label: '概览' },
		{ href: '/fulfillment/ready', label: '现货可履约' },
		{ href: '/fulfillment/containers', label: '到柜 + 提柜顺序' },
		{ href: '/fulfillment/gaps', label: '缺口与异常' },
		{ href: '/fulfillment/settings', label: '设置' }
	];

	onMount(init);

	function change() {
		savePrefs();
		load();
	}

	let win = $derived(ff.result?.window_days ?? ff.window ?? 30);
	let sort = $derived(ff.result?.sort ?? ff.sort ?? 'big_customer_cancel');
	let pct = $derived(ff.job && ff.job.total ? Math.round((ff.job.done / ff.job.total) * 100) : 0);
</script>

<div class="page-head" style="margin-bottom:var(--space-3)">
	<div>
		<h1>仓库订单履约建议</h1>
		<p class="text-muted" style="margin:0">
			{#if ff.result}
				{ff.result.run.warehouse} · 拉取于 {stamp(ff.result.run.pulled_at)}{ff.result.run.source === 'replay' ? '（回放）' : ''}
				· 建议，仅供参考
			{:else}
				建议，仅供参考
			{/if}
		</p>
	</div>
	<div style="display:flex;align-items:center;gap:var(--space-3);flex-wrap:wrap">
		{#if ff.job && ff.job.status === 'running'}
			<div class="stack small" style="align-items:flex-end">
				<span>{ff.job.stage}{ff.job.total ? ` ${ff.job.done}/${ff.job.total}` : '…'}</span>
				{#if ff.job.total}<div class="progress"><div style="width:{pct}%"></div></div>{/if}
			</div>
		{/if}
		<button class="btn" disabled={ff.job?.status === 'running'} onclick={startFetch}>拉取最新数据</button>
	</div>
</div>

{#if ff.job?.status === 'failed'}
	<div class="banner error">拉取失败：{ff.job.message}</div>
{:else if ff.job?.status === 'done'}
	<div class="banner ok">已拉取并保存。</div>
{:else if ff.job?.status === 'running' && !ff.job.total}
	<div class="banner">如果弹出了 Chrome 登录窗口，请在那里登录（含验证码）。登录后会自动开始拉取。</div>
{/if}

<nav class="subnav">
	{#each tabs as tab}
		<a href={tab.href} aria-current={page.url.pathname === tab.href ? 'page' : undefined}>{tab.label}</a>
	{/each}
</nav>

<div class="toolbar">
	<label class="field">
		仓库
		<select class="input" bind:value={ff.warehouse} onchange={() => { ff.run = null; change(); }}>
			{#each ff.meta?.warehouses ?? [ff.warehouse] as wh}
				<option value={wh}>{wh}</option>
			{/each}
		</select>
	</label>
	<span class="field" style="display:inline-flex;align-items:center;gap:6px">
		Ship Date 窗口
		<span class="seg" role="radiogroup" aria-label="窗口">
			{#each [7, 14, 30] as d}
				<label class="seg-opt">
					<input type="radio" name="window" checked={win === d} onchange={() => { ff.window = d; change(); }} />
					{d} 天
				</label>
			{/each}
		</span>
	</span>
	<span class="field" style="display:inline-flex;align-items:center;gap:6px">
		提柜排序
		<span class="seg" role="radiogroup" aria-label="提柜排序">
			<label class="seg-opt">
				<input type="radio" name="sort" checked={sort === 'big_customer_cancel'} onchange={() => { ff.sort = 'big_customer_cancel'; change(); }} />
				大客户 Cancel Date
			</label>
			<label class="seg-opt">
				<input type="radio" name="sort" checked={sort === 'ship_date'} onchange={() => { ff.sort = 'ship_date'; change(); }} />
				Ship Date
			</label>
		</span>
	</span>
	{#if ff.runs.length > 1}
		<label class="field">
			数据
			<select class="input" bind:value={ff.run} onchange={() => load()}>
				<option value={null}>最新</option>
				{#each ff.runs as r}
					<option value={r.id}>{stamp(r.pulled_at)}{r.source === 'replay' ? '（回放）' : ''} · {r.orders} 单</option>
				{/each}
			</select>
		</label>
	{/if}
	{#if ff.result}
		<span style="margin-left:auto;display:inline-flex;gap:var(--space-2)">
			<a class="btn btn-ghost" href={api.exportUrl({ version: 'warehouse', run: ff.result.run.id, window: ff.window, sort: ff.sort })}>导出仓库版</a>
			<a class="btn btn-ghost" href={api.exportUrl({ version: 'sales', run: ff.result.run.id, window: ff.window, sort: ff.sort })}>导出销售版</a>
		</span>
	{/if}
</div>

{#if ff.error}
	<div class="banner error">{ff.error}</div>
{/if}
{#each ff.result?.run.warnings ?? [] as w}
	<div class="banner error">这次拉取有一部分没成功：{w}。到柜相关的结果不完整。</div>
{/each}

{#if page.url.pathname === '/fulfillment/settings'}
	{@render children()}
{:else if ff.empty}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0 0 var(--space-3)">{ff.warehouse} 还没有拉过数据。</p>
		<button class="btn" disabled={ff.job?.status === 'running'} onclick={startFetch}>拉取最新数据</button>
		<p class="text-muted small" style="margin-top:var(--space-3)">会弹出 Chrome 登录窗口；登录后大约需要几分钟。</p>
	</div>
{:else if !ff.result && ff.loading}
	<div class="text-muted" style="padding:60px 0;text-align:center">加载中…</div>
{:else if ff.result}
	<div style="opacity:{ff.loading ? 0.55 : 1};transition:opacity 0.15s">
		{@render children()}
	</div>
{/if}
