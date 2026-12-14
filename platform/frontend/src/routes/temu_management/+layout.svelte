<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { tm, init, load, startFetch, syncSheet, stamp } from '$lib/temu_management/state.svelte';
	import { api } from '$lib/api/temu_management';
	import { t } from '$lib/i18n.svelte';

	let { children } = $props();

	let tabs = $derived([
		{ href: '/temu_management', label: t('库存与补货', 'Stock & replenishment') },
		{ href: '/temu_management/listings', label: t('Listing 管理', 'Listings') },
		{ href: '/temu_management/orders', label: t('Temu 订单', 'Temu orders') },
		{ href: '/temu_management/packing', label: t('多套装箱估算', 'Multi-set packing') },
		{ href: '/temu_management/shipping', label: t('发货 → my168', 'Shipping → my168') },
		{ href: '/temu_management/my168', label: t('my168 商品', 'my168 products') },
		{ href: '/temu_management/settings', label: t('设置', 'Settings') }
	]);

	onMount(init);

	let pct = $derived(tm.job && tm.job.total ? Math.round((tm.job.done / tm.job.total) * 100) : 0);
	let needs = $derived(
		tm.result ? (['purchase', 'transfer', 'to_retail'] as const).reduce((a, k) => a + (tm.result!.counts[k] ?? 0), 0) : 0
	);
	let busy = $derived(tm.job?.status === 'running' || tm.syncing);
	let noCatalog = $derived(tm.result !== null && tm.result.skus.length === 0 && tm.result.listings.length === 0);
</script>

<div class="page-head" style="margin-bottom:var(--space-3)">
	<div>
		<h1>{t('Temu 管理', 'Temu management')}</h1>
		<p class="text-muted" style="margin:0">
			{#if tm.result}
				{t('表格读取于', 'Sheet read')} {stamp(tm.result.sync?.at)}
				· {t('my168 拉取于', 'my168 pulled')} {stamp(tm.result.pull?.pulled_at)}
				{#if tm.result.pull}· {t(`近 30 天 ${tm.result.orders_counted} 张 Temu 订单`, `${tm.result.orders_counted} Temu orders in 30 days`)}{/if}
			{:else}
				{t('Temu SKU 在 NJ / CA 的电商、批发库存，Temu 订单销量，补货与调拨建议；listing 尺寸、重量、在售状态', 'Retail and wholesale stock of the Temu SKUs in NJ / CA, Temu order sales, replenishment and transfer suggestions; listing size, weight and live status')}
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
		<button class="btn btn-ghost" disabled={busy} onclick={syncSheet} title={t('只读 Google 表格，不登录 my168', 'Read the Google Sheet only; no my168 login')}>
			{tm.syncing ? t('读取中…', 'Reading…') : t('只同步表格', 'Sync sheet only')}
		</button>
		<button class="btn" disabled={busy} onclick={startFetch}>{t('刷新全部数据', 'Refresh all data')}</button>
	</div>
</div>

{#if tm.job?.status === 'failed'}
	<div class="banner error">{t('刷新失败：', 'Refresh failed: ')}{tm.job.message}</div>
{:else if tm.job?.status === 'done'}
	<div class="banner ok">{t('已刷新并保存。', 'Refreshed and saved.')}</div>
{:else if tm.job?.status === 'running' && !tm.job.total}
	<div class="banner">
		{t(
			'先读 Google 表格，再读 my168。如果弹出了 Chrome 窗口，请在那里登录 my168.com。',
			'The Google Sheet is read first, then my168. If a Chrome window opened, sign in to my168.com there.'
		)}
	</div>
{/if}
{#if tm.error}<div class="banner error">{tm.error}</div>{/if}
{#if tm.notice}<div class="banner ok">{tm.notice}</div>{/if}
{#each [...(tm.result?.pull?.warnings ?? []), ...(tm.result?.sync?.warnings ?? [])] as w}
	<div class="banner">{w}</div>
{/each}

<nav class="subnav">
	{#each tabs as tab}
		<a href={tab.href} aria-current={page.url.pathname === tab.href ? 'page' : undefined}>
			{tab.label}{#if tab.href === '/temu_management' && needs}<span class="text-muted small"> {needs}</span>{/if}
		</a>
	{/each}
</nav>

{#if tm.pulls.length > 1 && page.url.pathname === '/temu_management'}
	<div class="toolbar">
		<label class="field">
			{t('库存数据', 'Stock data')}
			<select class="input" bind:value={tm.pull} onchange={() => load()}>
				<option value={null}>{t('最新', 'Latest')}</option>
				{#each tm.pulls as p}
					<option value={p.id}>{stamp(p.pulled_at)}</option>
				{/each}
			</select>
		</label>
	</div>
{/if}

{#if page.url.pathname === '/temu_management/settings' || page.url.pathname === '/temu_management/orders'}
	{@render children()}
{:else if noCatalog}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0 0 var(--space-3)">{t('还没有读过 Temu 选品表。', 'The Temu sheet has not been read yet.')}</p>
		<button class="btn" disabled={busy} onclick={syncSheet}>{t('读取表格', 'Read the sheet')}</button>
	</div>
{:else if !tm.result && tm.loading}
	<div class="text-muted" style="padding:60px 0;text-align:center">{t('加载中…', 'Loading…')}</div>
{:else if tm.result}
	<div style="opacity:{tm.loading ? 0.55 : 1};transition:opacity 0.15s">
		{@render children()}
	</div>
{/if}
