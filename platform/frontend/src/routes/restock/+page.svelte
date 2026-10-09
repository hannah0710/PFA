<script lang="ts">
	import { restockApi, type Overview } from '$lib/api/restock';
	import { rs, currentDay, changed, fmt } from '$lib/restock/state.svelte';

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
	<title>概览 — 补货建议</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}

{#if o}
	<h2 style="font-size:22px;margin:0 0 4px">{o.day} 概览</h2>
	<p class="text-muted small" style="margin:0 0 var(--space-3)">
		{o.products} 个商品（不含 {o.jewelry} 个首饰） · 最近一天{o.latest_recorded ? '已录入' : '未录入（按近两天合计计算）'} · 使用{o.settings_source}
	</p>

	{#if o.stale}
		<div class="banner error">
			<b>销量可能还没刷新：</b>{o.stale[0]}/{o.stale[1]} 个商品的近 1/2/7/30 天销量和 {o.stale[2]} 完全一样。建议等页面刷新后重新拉取。
		</div>
	{/if}

	<div class="card-kicker" style="margin:var(--space-3) 0 var(--space-2)">今日待办</div>
	<div class="grid-cards">
		<a class="card elev-sm hot" href="/restock/actions">
			<div class="card-kicker">今日 P0</div>
			<div class="card-title">{o.summary.p0}</div>
			<p class="card-body">最紧急，今天必须做</p>
		</a>
		<a class="card elev-sm" href="/restock/actions">
			<div class="card-kicker">今日 P1</div>
			<div class="card-title">{o.summary.p1}</div>
			<p class="card-body">今天建议做</p>
		</a>
		{#each Object.entries(o.summary.tabs) as [key, t]}
			<a class="card elev-sm" href="/restock/actions?tab={key}&all=1">
				<div class="card-kicker">{t.label}</div>
				<div class="card-title">{t.count}</div>
				<p class="card-body">{fmt(t.cases)} 箱 · {fmt(t.pcs)} 件 · P0/P1 {t.urgent} 条</p>
			</a>
		{/each}
		{#if o.summary.boss}
			<a class="card elev-sm" href="/restock/actions?only_boss=1&all=1">
				<div class="card-kicker">外部 adhoc 需求</div>
				<div class="card-title">{o.summary.boss}</div>
				<p class="card-body">已合并进操作清单</p>
			</a>
		{/if}
	</div>

	<div class="card-kicker" style="margin:var(--space-6) 0 var(--space-2)">需要关注</div>
	<div class="grid-cards">
		{#each Object.entries(o.summary.hints) as [k, n]}
			<a class="card elev-sm" href="/restock/attention?kind={encodeURIComponent(k)}">
				<div class="card-kicker">{k}</div>
				<div class="card-title">{n}</div>
			</a>
		{/each}
		<a class="card elev-sm" href="/restock/attention?kind={encodeURIComponent('直播间 listing 调整')}">
			<div class="card-kicker">直播间 listing 调整</div>
			<div class="card-title">{o.summary.listing}</div>
		</a>
		<a class="card elev-sm" href="/restock/attention?kind={encodeURIComponent('缺口无法解决')}">
			<div class="card-kicker">缺口无法解决</div>
			<div class="card-title">{o.summary.attention}</div>
			<p class="card-body">PX / 无货可调</p>
		</a>
	</div>

	{#if o.notes.length || o.order_verdicts.length}
		<div class="card section">
			<div class="card-kicker">本次数据说明</div>
			<ul class="small" style="margin:var(--space-2) 0 0;padding-left:18px">
				{#each o.notes as n}<li>{n}</li>{/each}
				{#if o.order_verdicts.length}
					<li>未确认订单：{o.order_verdicts.map((v) => `${v.label} ${v.count} 张`).join('，')}</li>
				{/if}
			</ul>
		</div>
	{/if}

	<div style="display:flex;gap:var(--space-2);margin-top:var(--space-4);flex-wrap:wrap">
		<button class="btn" disabled={busy} onclick={recompute}>用当前参数重新计算这一天</button>
		<a class="btn btn-ghost" href={restockApi.exportUrl(o.day)}>导出 Excel</a>
	</div>
{:else if !error}
	<div class="text-muted" style="padding:60px 0;text-align:center">计算中…</div>
{/if}
