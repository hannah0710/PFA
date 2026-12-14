<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { tm, init, load, startFetch, stamp } from '$lib/temu_management/state.svelte';
	import { api } from '$lib/api/temu_management';
	import { t } from '$lib/i18n.svelte';

	let { children } = $props();

	let tabs = $derived([
		{ href: '/temu_management', label: t('库存与补货', 'Stock & replenishment') },
		{ href: '/temu_management/listings', label: t('Listing 管理', 'Listings') },
		{ href: '/temu_management/settings', label: t('设置与导入', 'Settings & import') }
	]);

	onMount(init);

	let pct = $derived(tm.job && tm.job.total ? Math.round((tm.job.done / tm.job.total) * 100) : 0);
	let needs = $derived(
		tm.result ? (['purchase', 'transfer', 'to_retail'] as const).reduce((a, k) => a + (tm.result!.counts[k] ?? 0), 0) : 0
	);
	let empty = $derived(tm.result !== null && tm.result.skus.length === 0);
</script>

<div class="page-head" style="margin-bottom:var(--space-3)">
	<div>
		<h1>{t('Temu 管理', 'Temu management')}</h1>
		<p class="text-muted" style="margin:0">
			{#if tm.result?.pull}
				{t(
					`库存拉取于 ${stamp(tm.result.pull.pulled_at)} · ${tm.result.pull.found}/${tm.result.pull.skus} 个 SKU 在报表里 · ${tm.result.listings.length} 个 listing`,
					`Stock pulled ${stamp(tm.result.pull.pulled_at)} · ${tm.result.pull.found}/${tm.result.pull.skus} SKUs in the report · ${tm.result.listings.length} listings`
				)}
			{:else}
				{t('Temu SKU 在 NJ / CA 各仓的电商、批发现货和在途；Listing 尺寸、重量、在售状态', 'Retail and wholesale stock, on hand and incoming, of the Temu SKUs in each NJ / CA warehouse; listing dimensions, weight and live status')}
			{/if}
		</p>
	</div>
	<div style="display:flex;align-items:center;gap:var(--space-3);flex-wrap:wrap">
		{#if tm.job && tm.job.status === 'running'}
			<div class="stack small" style="align-items:flex-end">
				<span>{tm.job.stage}{tm.job.total ? ` ${tm.job.done}/${tm.job.total}` : '…'}</span>
				{#if tm.job.total}<div class="progress"><div style="width:{pct}%"></div></div>{/if}
			</div>
		{/if}
		{#if tm.result?.skus.length}
			<a class="btn btn-ghost" href={api.exportUrl(tm.pull)}>{t('导出 Excel', 'Export Excel')}</a>
		{/if}
		<button class="btn" disabled={tm.job?.status === 'running' || empty} onclick={startFetch}>{t('拉取最新库存', 'Pull latest stock')}</button>
	</div>
</div>

{#if tm.job?.status === 'failed'}
	<div class="banner error">{t('拉取失败：', 'Pull failed: ')}{tm.job.message}</div>
{:else if tm.job?.status === 'done'}
	<div class="banner ok">{t('已拉取并保存。', 'Pulled and saved.')}</div>
{:else if tm.job?.status === 'running' && !tm.job.total}
	<div class="banner">
		{t(
			'如果弹出了 Chrome 登录窗口，请在那里登录 biz.pfa.com（含验证码）。',
			'If a Chrome login window opened, sign in to biz.pfa.com there (including the verification code).'
		)}
	</div>
{/if}
{#if tm.error}<div class="banner error">{tm.error}</div>{/if}
{#each tm.result?.pull?.warnings ?? [] as w}
	<div class="banner">{w}</div>
{/each}

<nav class="subnav">
	{#each tabs as tab}
		<a href={tab.href} aria-current={page.url.pathname === tab.href ? 'page' : undefined}>
			{tab.label}{#if tab.href === '/temu_management' && needs}<span class="text-muted small"> {needs}</span>{/if}
		</a>
	{/each}
</nav>

{#if tm.pulls.length > 1 && page.url.pathname !== '/temu_management/settings'}
	<div class="toolbar">
		<label class="field">
			{t('库存数据', 'Stock data')}
			<select class="input" bind:value={tm.pull} onchange={() => load()}>
				<option value={null}>{t('最新', 'Latest')}</option>
				{#each tm.pulls as p}
					<option value={p.id}>{stamp(p.pulled_at)} · {p.found}/{p.skus} SKU</option>
				{/each}
			</select>
		</label>
	</div>
{/if}

{#if page.url.pathname === '/temu_management/settings'}
	{@render children()}
{:else if empty}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0 0 var(--space-3)">{t('还没有导入 Temu 选品表。', 'No Temu catalog imported yet.')}</p>
		<a class="btn" href="/temu_management/settings">{t('去导入', 'Import it')}</a>
	</div>
{:else if !tm.result && tm.loading}
	<div class="text-muted" style="padding:60px 0;text-align:center">{t('加载中…', 'Loading…')}</div>
{:else if tm.result}
	<div style="opacity:{tm.loading ? 0.55 : 1};transition:opacity 0.15s">
		{@render children()}
	</div>
{/if}
