<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { pc, init, load, choose, startFetch, stamp, rangeQuery, type Preset } from '$lib/pfacom/state.svelte';
	import { api } from '$lib/api/pfacom';
	import { t } from '$lib/i18n.svelte';

	let { children } = $props();

	let tabs = $derived([
		{ href: '/pfacom', label: t('总览', 'Overview') },
		{ href: '/pfacom/orders', label: t('订单', 'Orders') },
		{ href: '/pfacom/customers', label: t('客户与复购', 'Customers & repeat') },
		{ href: '/pfacom/fulfillment', label: t('履约', 'Fulfillment') },
		{ href: '/pfacom/settings', label: t('设置', 'Settings') }
	]);
	let presets = $derived<{ key: Preset; label: string }[]>([
		{ key: 'launch', label: t('试运营至今', 'Since launch') },
		{ key: 'month', label: t('本月', 'This month') },
		{ key: '30', label: t('近 30 天', 'Last 30 days') },
		{ key: '7', label: t('近 7 天', 'Last 7 days') },
		{ key: 'custom', label: t('自定义', 'Custom') }
	]);

	onMount(init);

	let pct = $derived(pc.job && pc.job.total ? Math.round((pc.job.done / pc.job.total) * 100) : 0);
	let waiting = $derived(pc.result ? pc.result.backlog.length + pc.result.unpaid.length : 0);
</script>

<div class="page-head" style="margin-bottom:var(--space-3)">
	<div>
		<h1>{t('PFA.com 订单看板', 'PFA.com order dashboard')}</h1>
		<p class="text-muted" style="margin:0">
			{#if pc.result}
				{t(
					`拉取于 ${stamp(pc.result.run.pulled_at)} · PFA.com 共 ${pc.result.run.total} 张销售订单 · 日期按 ${pc.result.range.timezone}`,
					`Pulled ${stamp(pc.result.run.pulled_at)} · ${pc.result.run.total} PFA.com sales orders · dates in ${pc.result.range.timezone}`
				)}
			{:else}
				{t('每天多少订单、谁下的单、完成和复购、发货快不快', 'Orders per day, who placed them, completion and repeat buying, how fast they ship')}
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
		<button class="btn" disabled={pc.job?.status === 'running'} onclick={startFetch}>{t('拉取最新数据', 'Pull latest data')}</button>
	</div>
</div>

{#if pc.job?.status === 'failed'}
	<div class="banner error">{t('拉取失败：', 'Pull failed: ')}{pc.job.message}</div>
{:else if pc.job?.status === 'done'}
	<div class="banner ok">{t('已拉取并保存。', 'Pulled and saved.')}</div>
{:else if pc.job?.status === 'running' && !pc.job.total}
	<div class="banner">
		{t(
			'如果弹出了 Chrome 登录窗口，请在那里登录（含验证码）。拉取时会把账号临时切到 PFA.com 读付款记录，结束后自动切回原来的公司。',
			'If a Chrome login window opened, sign in there (including the verification code). The pull briefly switches the account to PFA.com to read payments, then switches back to the original company.'
		)}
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
		<span class="seg" role="radiogroup" aria-label={t('日期范围', 'Date range')}>
			{#each presets as p}
				<label class="seg-opt">
					<input type="radio" name="preset" checked={pc.preset === p.key} onchange={() => choose(p.key)} />
					{p.label}
				</label>
			{/each}
		</span>
		{#if pc.preset === 'custom'}
			<label class="field">{t('从', 'From')} <input class="input" type="date" bind:value={pc.start} onchange={() => load()} /></label>
			<label class="field">{t('到', 'To')} <input class="input" type="date" bind:value={pc.end} onchange={() => load()} /></label>
		{:else}
			<span class="text-muted">{pc.result.range.start} – {pc.result.range.end} · {t(`${pc.result.range.days} 天`, `${pc.result.range.days} days`)}</span>
		{/if}
		{#if pc.runs.length > 1}
			<label class="field">
				{t('数据', 'Data')}
				<select class="input" bind:value={pc.run} onchange={() => load()}>
					<option value={null}>{t('最新', 'Latest')}</option>
					{#each pc.runs as r}
						<option value={r.id}>{stamp(r.pulled_at)} · {t(`${r.orders} 单`, `${r.orders} orders`)}</option>
					{/each}
				</select>
			</label>
		{/if}
		<span style="margin-left:auto">
			<a class="btn btn-ghost" href={api.exportUrl(rangeQuery())}>{t('导出 Excel', 'Export Excel')}</a>
		</span>
	</div>
{/if}

{#if pc.error}
	<div class="banner error">{pc.error}</div>
{/if}
{#each pc.result?.run.warnings ?? [] as w}
	<div class="banner error">{t('这次拉取有一部分没成功：', 'Part of this pull failed: ')}{w}</div>
{/each}

{#if page.url.pathname === '/pfacom/settings'}
	{@render children()}
{:else if pc.empty}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0 0 var(--space-3)">{t('还没有拉过 PFA.com 订单数据。', 'No PFA.com order data pulled yet.')}</p>
		<button class="btn" disabled={pc.job?.status === 'running'} onclick={startFetch}>{t('拉取最新数据', 'Pull latest data')}</button>
		<p class="text-muted small" style="margin-top:var(--space-3)">
			{t(
				'会弹出 Chrome 登录窗口；登录后不到一分钟（第一次约 1,300 个请求，之后只查没结束的订单）。',
				'A Chrome login window opens; after signing in it takes under a minute (about 1,300 requests the first time, then only orders still open).'
			)}
		</p>
	</div>
{:else if !pc.result && pc.loading}
	<div class="text-muted" style="padding:60px 0;text-align:center">{t('加载中…', 'Loading…')}</div>
{:else if pc.result}
	<div style="opacity:{pc.loading ? 0.55 : 1};transition:opacity 0.15s">
		{@render children()}
	</div>
{/if}
