<script lang="ts">
	import { page } from '$app/state';
	import { restockApi, type Attention } from '$lib/api/restock';
	import { rs, currentDay, fmt } from '$lib/restock/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let LISTING = $derived(t('直播间 listing 调整', 'Live-stream listing'));
	let GAPS = $derived(t('缺口无法解决', 'Gaps without a fix'));

	let picked = $state(page.url.searchParams.get('kind') ?? '');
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
	// A kind named in the other language (after switching) shows everything.
	let kind = $derived(kinds.some(([k]) => k === picked) ? picked : '');
	let hints = $derived(a ? (kind ? a.hints.filter((h) => h.type === kind) : a.hints) : []);
	let showListing = $derived(!!a?.listing.length && (!kind || kind === LISTING));
	let showGaps = $derived(!!a?.gaps.length && (!kind || kind === GAPS));
</script>

<svelte:head>
	<title>{t('需要关注 — 补货建议', 'Attention — Restock')}</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}

{#if a}
	<h2 style="font-size:22px;margin:0 0 4px">{t('需要关注', 'Attention')} · {a.day}</h2>
	<p class="text-muted small" style="margin:0 0 var(--space-3)">{t('这些不是 ERP 里直接执行的操作，需要人来判断或跟进。', 'These are not operations to run in the ERP; they need someone to judge or follow up.')}</p>

	<div class="pills" style="margin-bottom:var(--space-3)">
		<button class:on={!kind} onclick={() => (picked = '')}>{t('全部', 'All')}</button>
		{#each kinds as [k, n]}
			<button class:on={kind === k} onclick={() => (picked = k)}>{k}<span class="n">{n}</span></button>
		{/each}
	</div>

	{#if hints.length}
		<h3 style="font-size:18px;margin:var(--space-3) 0 var(--space-2)">{t('提示', 'Hints')}</h3>
		<div class="table-card table-wrap">
			<table class="table" style="min-width:760px">
				<thead><tr><th>{t('类型', 'Type')}</th><th>{t('商品', 'Product')}</th><th>{t('区域', 'Region')}</th><th class="num">{t('排名', 'Rank')}</th><th>{t('说明', 'Detail')}</th></tr></thead>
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
		<h3 style="font-size:18px;margin:var(--space-6) 0 4px">{t('直播间 listing 调整', 'Live-stream listing')}</h3>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">{t('锁的是晚于覆盖天数才到的期货，中间会断货', 'The lock is on expected stock landing after cover runs out, so there will be a gap')}</p>
		<div class="table-card table-wrap">
			<table class="table" style="min-width:760px">
				<thead><tr><th>{t('商品', 'Product')}</th><th>{t('区域', 'Region')}</th><th class="num">{t('排名', 'Rank')}</th><th>{t('说明', 'Detail')}</th></tr></thead>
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
		<h3 style="font-size:18px;margin:var(--space-6) 0 4px">{t('缺口无法用调拨或锁货解决', 'Gaps transfers or locks cannot fix')}</h3>
		<p class="text-muted small" style="margin:0 0 var(--space-2)">{t('PX = 源头全部用上也撑不过一周；其余是一箱都凑不出', "PX = the whole source won't last a week; the rest can't make up even one case")}</p>
		<div class="table-card table-wrap">
			<table class="table" style="min-width:960px">
				<thead>
					<tr><th>{t('商品', 'Product')}</th><th>{t('区域', 'Region')}</th><th>{t('类型', 'Type')}</th><th>{t('优先级', 'Priority')}</th><th class="num">{t('排名', 'Rank')}</th><th class="num">{t('缺口（件）', 'Gap (pcs)')}</th><th class="num">{t('覆盖天数', 'Cover days')}</th><th>{t('原因', 'Reason')}</th></tr>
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
	<div class="text-muted" style="padding:60px 0;text-align:center">{t('计算中…', 'Computing…')}</div>
{/if}
