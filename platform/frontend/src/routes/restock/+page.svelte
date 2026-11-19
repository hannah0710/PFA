<script lang="ts">
	import { restockApi, type Overview } from '$lib/api/restock';
	import { rs, currentDay, changed, fmt } from '$lib/restock/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let o = $state<Overview | null>(null);
	let error = $state('');
	let busy = $state(false);

	$effect(() => {
		rs.version;
		const d = currentDay();
		restockApi.overview(d).then((x) => { o = x; error = ''; }).catch((e) => (error = e.message));
	});

	async function recompute() {
		if (!o) return;
		busy = true;
		await restockApi.recompute(o.day);
		busy = false;
		changed();
	}
</script>

<svelte:head>
	<title>{t('概览 — 补货建议', 'Overview — Restock')}</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}

{#if o}
	<h2 style="font-size:22px;margin:0 0 4px">{o.day} {t('概览', 'overview')}</h2>
	<p class="text-muted small" style="margin:0 0 var(--space-3)">
		{t(`${o.products} 个商品（不含 ${o.jewelry} 个首饰）`, `${o.products} products (excluding ${o.jewelry} jewelry)`)}
		· {o.latest_recorded ? t('最近一天已录入', 'last day recorded') : t('最近一天未录入（按近两天合计计算）', 'last day not recorded (using the 2-day total)')}
		· {t('使用', 'using ')}{o.settings_source}
	</p>

	{#if o.stale}
		<div class="banner error">
			<b>{t('销量可能还没刷新：', 'Sales may not be refreshed yet: ')}</b>{t(
				`${o.stale[0]}/${o.stale[1]} 个商品的近 1/2/7/30 天销量和 ${o.stale[2]} 完全一样。建议等页面刷新后重新拉取。`,
				`${o.stale[0]}/${o.stale[1]} products have exactly the same 1/2/7/30-day sales as ${o.stale[2]}. Wait for the report to refresh, then pull again.`
			)}
		</div>
	{/if}

	<div class="card-kicker" style="margin:var(--space-3) 0 var(--space-2)">{t('今日待办', 'To do today')}</div>
	<div class="grid-cards">
		<a class="card elev-sm hot" href="/restock/actions">
			<div class="card-kicker">{t('今日 P0', 'P0 today')}</div>
			<div class="card-title">{o.summary.p0}</div>
			<p class="card-body">{t('最紧急，今天必须做', 'Most urgent: must be done today')}</p>
		</a>
		<a class="card elev-sm" href="/restock/actions">
			<div class="card-kicker">{t('今日 P1', 'P1 today')}</div>
			<div class="card-title">{o.summary.p1}</div>
			<p class="card-body">{t('今天建议做', 'Suggested for today')}</p>
		</a>
		{#each Object.entries(o.summary.tabs) as [key, tab]}
			<a class="card elev-sm" href="/restock/actions?tab={key}&all=1">
				<div class="card-kicker">{tab.label}</div>
				<div class="card-title">{tab.count}</div>
				<p class="card-body">{t(`${fmt(tab.cases)} 箱 · ${fmt(tab.pcs)} 件 · P0/P1 ${tab.urgent} 条`, `${fmt(tab.cases)} cases · ${fmt(tab.pcs)} pcs · ${tab.urgent} P0/P1`)}</p>
			</a>
		{/each}
		{#if o.summary.boss}
			<a class="card elev-sm" href="/restock/actions?only_boss=1&all=1">
				<div class="card-kicker">{t('外部 adhoc 需求', 'External ad-hoc requests')}</div>
				<div class="card-title">{o.summary.boss}</div>
				<p class="card-body">{t('已合并进操作清单', 'Merged into the actions')}</p>
			</a>
		{/if}
	</div>

	<div class="card-kicker" style="margin:var(--space-6) 0 var(--space-2)">{t('需要关注', 'Attention')}</div>
	<div class="grid-cards">
		{#each Object.entries(o.summary.hints) as [k, n]}
			<a class="card elev-sm" href="/restock/attention?kind={encodeURIComponent(k)}">
				<div class="card-kicker">{k}</div>
				<div class="card-title">{n}</div>
			</a>
		{/each}
		<a class="card elev-sm" href="/restock/attention?kind={encodeURIComponent(t('直播间 listing 调整', 'Live-stream listing'))}">
			<div class="card-kicker">{t('直播间 listing 调整', 'Live-stream listing')}</div>
			<div class="card-title">{o.summary.listing}</div>
		</a>
		<a class="card elev-sm" href="/restock/attention?kind={encodeURIComponent(t('缺口无法解决', 'Gaps without a fix'))}">
			<div class="card-kicker">{t('缺口无法解决', 'Gaps without a fix')}</div>
			<div class="card-title">{o.summary.attention}</div>
			<p class="card-body">{t('PX / 无货可调', 'PX / nothing to move')}</p>
		</a>
	</div>

	{#if o.notes.length || o.order_verdicts.length}
		<div class="card section">
			<div class="card-kicker">{t('本次数据说明', 'About this data')}</div>
			<ul class="small" style="margin:var(--space-2) 0 0;padding-left:18px">
				{#each o.notes as n}<li>{n}</li>{/each}
				{#if o.order_verdicts.length}
					<li>{t('未确认订单：', 'Unconfirmed orders: ')}{o.order_verdicts.map((v) => `${v.label} ${v.count}`).join(t('，', ', '))}</li>
				{/if}
			</ul>
		</div>
	{/if}

	<div style="display:flex;gap:var(--space-2);margin-top:var(--space-4);flex-wrap:wrap">
		<button class="btn" disabled={busy} onclick={recompute}>{t('用当前参数重新计算这一天', 'Recompute this day with the current settings')}</button>
		<a class="btn btn-ghost" href={restockApi.exportUrl(o.day)}>{t('导出 Excel', 'Export Excel')}</a>
	</div>
{:else if !error}
	<div class="text-muted" style="padding:60px 0;text-align:center">{t('计算中…', 'Computing…')}</div>
{/if}
