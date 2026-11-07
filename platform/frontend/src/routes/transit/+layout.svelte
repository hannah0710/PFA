<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { tr, init, load, savePrefs, startFetch, stamp } from '$lib/transit/state.svelte';
	import { api } from '$lib/api/transit';
	import { t } from '$lib/i18n.svelte';

	let { children } = $props();

	let tabs = $derived([
		{ href: '/transit', label: t('总览', 'Overview') },
		{ href: '/transit/containers', label: t('在途柜', 'Containers') },
		{ href: '/transit/calendar', label: t('到柜日历', 'Arrival calendar') },
		{ href: '/transit/moves', label: t('调仓', 'Moves') },
		{ href: '/transit/exceptions', label: t('异常', 'Exceptions') },
		{ href: '/transit/settings', label: t('设置', 'Settings') }
	]);

	onMount(init);

	let pct = $derived(tr.job && tr.job.total ? Math.round((tr.job.done / tr.job.total) * 100) : 0);
	let issues = $derived(tr.result ? Object.values(tr.result.summary.issues).reduce((a, b) => a + b, 0) : 0);
</script>

<div class="page-head" style="margin-bottom:var(--space-3)">
	<div>
		<h1>{t('海运在途监控', 'Ocean transit monitor')}</h1>
		<p class="text-muted" style="margin:0">
			{#if tr.result}
				{t(
					`拉取于 ${stamp(tr.result.run.pulled_at)} · 共 ${tr.result.run.total} 个海运运输单 · 数据来自门户运输单，ETA 以系统为准`,
					`Pulled ${stamp(tr.result.run.pulled_at)} · ${tr.result.run.total} ocean transport orders · from the portal's transport orders; ETAs as in the system`
				)}
			{:else}
				{t('海上有哪些柜、什么时候到、柜里有什么、卸不卸得过来', "Which containers are at sea, when they arrive, what's in them, and whether unloading can keep up")}
			{/if}
		</p>
	</div>
	<div style="display:flex;align-items:center;gap:var(--space-3);flex-wrap:wrap">
		{#if tr.job && tr.job.status === 'running'}
			<div class="stack small" style="align-items:flex-end">
				<span>{tr.job.stage}{tr.job.total ? ` ${tr.job.done}/${tr.job.total}` : '…'}</span>
				{#if tr.job.total}<div class="progress"><div style="width:{pct}%"></div></div>{/if}
			</div>
		{/if}
		<button class="btn" disabled={tr.job?.status === 'running'} onclick={startFetch}>{t('拉取最新数据', 'Pull latest data')}</button>
	</div>
</div>

{#if tr.job?.status === 'failed'}
	<div class="banner error">{t('拉取失败：', 'Pull failed: ')}{tr.job.message}</div>
{:else if tr.job?.status === 'done'}
	<div class="banner ok">{t('已拉取并保存。', 'Pulled and saved.')}</div>
{:else if tr.job?.status === 'running' && !tr.job.total}
	<div class="banner">{t('如果弹出了 Chrome 登录窗口，请在那里登录（含验证码）。登录后会自动开始拉取。', 'If a Chrome login window opened, sign in there (including the verification code). The pull starts by itself after login.')}</div>
{/if}

<nav class="subnav">
	{#each tabs as tab}
		<a href={tab.href} aria-current={page.url.pathname === tab.href ? 'page' : undefined}>
			{tab.label}{#if tab.href === '/transit/exceptions' && issues}<span class="text-muted small"> {issues}</span>{/if}{#if tab.href === '/transit/moves' && tr.result?.summary.moves}<span class="text-muted small"> {tr.result.summary.moves}</span>{/if}
		</a>
	{/each}
</nav>

{#if tr.result && page.url.pathname !== '/transit/settings'}
	<div class="toolbar">
		<span class="field" style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap">
			{t('仓库', 'Warehouse')}
			<span class="seg" role="radiogroup" aria-label={t('仓库', 'Warehouse')}>
				{#each ['', ...tr.result.warehouses] as wh}
					<label class="seg-opt">
						<input type="radio" name="warehouse" checked={tr.warehouse === wh} onchange={() => { tr.warehouse = wh; savePrefs(); }} />
						{wh || t('全部', 'All')}
					</label>
				{/each}
			</span>
		</span>
		{#if tr.runs.length > 1}
			<label class="field">
				{t('数据', 'Data')}
				<select class="input" bind:value={tr.run} onchange={() => load()}>
					<option value={null}>{t('最新', 'Latest')}</option>
					{#each tr.runs as r}
						<option value={r.id}>{stamp(r.pulled_at)} · {t(`${r.containers} 柜`, `${r.containers} containers`)}</option>
					{/each}
				</select>
			</label>
		{/if}
		<span style="margin-left:auto">
			<a class="btn btn-ghost" href={api.exportUrl(tr.result.run.id)}>{t('导出 Excel', 'Export Excel')}</a>
		</span>
	</div>
{/if}

{#if tr.error}
	<div class="banner error">{tr.error}</div>
{/if}
{#each tr.result?.run.warnings ?? [] as w}
	<div class="banner error">{t('这次拉取有一部分没成功：', 'Part of this pull failed: ')}{w}</div>
{/each}

{#if page.url.pathname === '/transit/settings'}
	{@render children()}
{:else if tr.empty}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0 0 var(--space-3)">{t('还没有拉过在途柜数据。', 'No transit data pulled yet.')}</p>
		<button class="btn" disabled={tr.job?.status === 'running'} onclick={startFetch}>{t('拉取最新数据', 'Pull latest data')}</button>
		<p class="text-muted small" style="margin-top:var(--space-3)">{t('会弹出 Chrome 登录窗口；登录后大约需要几分钟。', 'A Chrome login window opens; after signing in it takes a few minutes.')}</p>
	</div>
{:else if !tr.result && tr.loading}
	<div class="text-muted" style="padding:60px 0;text-align:center">{t('加载中…', 'Loading…')}</div>
{:else if tr.result}
	<div style="opacity:{tr.loading ? 0.55 : 1};transition:opacity 0.15s">
		{@render children()}
	</div>
{/if}
