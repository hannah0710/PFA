<script lang="ts">
	import { page } from '$app/state';
	import { restockApi, type Attention } from '$lib/api/restock';
	import { rs, currentDay, fmt } from '$lib/restock/state.svelte';

	const LISTING = '直播间 listing 调整';
	const GAPS = '缺口无法解决';

	let kind = $state(page.url.searchParams.get('kind') ?? '');
	let a = $state<Attention | null>(null);
	let error = $state('');

	$effect(() => {
		rs.version;
		restockApi.attention(currentDay()).then((x) => { a = x; error = ''; }).catch((e) => (error = e.message));
	});

	let kinds = $derived.by(() => {
		if (!a) return [] as [string, number][];
		const counts = new Map<string, number>();
		for (const h of a.hints) counts.set(h.type, (counts.get(h.type) ?? 0) + 1);
		if (a.listing.length) counts.set(LISTING, a.listing.length);
		if (a.gaps.length) counts.set(GAPS, a.gaps.length);
		return [...counts];
	});
	let hints = $derived(a ? (kind ? a.hints.filter((h) => h.type === kind) : a.hints) : []);
	let showListing = $derived(!!a?.listing.length && (!kind || kind === LISTING));
	let showGaps = $derived(!!a?.gaps.length && (!kind || kind === GAPS));
</script>

<svelte:head>
	<title>需要关注 — 补货建议</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}

{#if a}
	<h2 style="font-size:22px;margin:0 0 4px">需要关注 · {a.day}</h2>
	<p class="text-muted small" style="margin:0 0 var(--space-3)">这些不是 ERP 里直接执行的操作，需要人来判断或跟进。</p>

	<div class="pills" style="margin-bottom:var(--space-3)">
		<button class:on={!kind} onclick={() => (kind = '')}>全部</button>
		{#each kinds as [k, n]}
			<button class:on={kind === k} onclick={() => (kind = k)}>{k}<span class="n">{n}</span></button>
		{/each}
	</div>

	{#if hints.length}
		<h3 style="font-size:18px;margin:var(--space-3) 0 var(--space-2)">提示</h3>
		<div class="table-card table-wrap">
			<table class="table" style="min-width:760px">
				<thead><tr><th>类型</th><th>商品</th><th>区域</th><th class="num">排名</th><th>说明</th></tr></thead>
				<tbody>
					{#each hints as h}
						<tr style="vertical-align:top">
							<td class="nowrap"><span class="note">{h.type}</span></td>
							<td style="max-width:240px"><span class="code">{h.code}</span><span class="desc">{h.name}</span></td>
							<td class="nowrap">{h.region}</td>
							<td class="num">{fmt(h.sales_rank)}</td>
							<td>{h.text}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}

	{#if showListing}
		<h3 style="font-size:18px;margin:var(--space-6) 0 4px">直播间 listing 调整</h3>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">锁的是晚于覆盖天数才到的期货，中间会断货</p>
		<div class="table-card table-wrap">
			<table class="table" style="min-width:760px">
				<thead><tr><th>商品</th><th>区域</th><th class="num">排名</th><th>说明</th></tr></thead>
				<tbody>
					{#each a.listing as l}
						<tr style="vertical-align:top">
							<td style="max-width:240px"><span class="code">{l.code}</span><span class="desc">{l.name}</span></td>
							<td class="nowrap">{l.region}</td>
							<td class="num">{fmt(l.sales_rank)}</td>
							<td>{l.text}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}

	{#if showGaps}
		<h3 style="font-size:18px;margin:var(--space-6) 0 4px">缺口无法用调拨或锁货解决</h3>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">PX = 源头全部用上也撑不过一周；其余是一箱都凑不出</p>
		<div class="table-card table-wrap">
			<table class="table" style="min-width:960px">
				<thead>
					<tr><th>商品</th><th>区域</th><th>类型</th><th>优先级</th><th class="num">排名</th><th class="num">缺口（件）</th><th class="num">覆盖天数</th><th>原因</th></tr>
				</thead>
				<tbody>
					{#each a.gaps as g}
						<tr style="vertical-align:top">
							<td style="max-width:240px"><span class="code">{g.code}</span><span class="desc">{g.name}</span></td>
							<td>{g.region}</td>
							<td class="nowrap">{g.type}</td>
							<td><span class="tier tier-{g.tier}">{g.tier}</span></td>
							<td class="num">{fmt(g.sales_rank)}</td>
							<td class="num">{fmt(g.gap)}</td>
							<td class="num">{g.cover_days}</td>
							<td style="min-width:240px">{g.reason}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
{:else if !error}
	<div class="text-muted" style="padding:60px 0;text-align:center">计算中…</div>
{/if}
