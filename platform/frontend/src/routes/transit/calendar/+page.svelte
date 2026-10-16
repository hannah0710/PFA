<script lang="ts">
	import { tr, picked, md, n, weekday } from '$lib/transit/state.svelte';

	let r = $derived(tr.result!);
	let cal = $derived(r.calendar.filter((c) => picked(c.warehouse)));
	let byKey = $derived(Object.fromEntries(r.containers.map((c) => [c.key, c])));
	let chosen = $state<{ warehouse: string; day: string } | null>(null);

	let detail = $derived.by(() => {
		if (!chosen) return [];
		const c = cal.find((x) => x.warehouse === chosen!.warehouse);
		const d = c?.days.find((x) => x.day === chosen!.day);
		return (d?.arriving ?? []).map((k) => byKey[k]).filter(Boolean);
	});

	const LEVEL: Record<string, string> = { ok: '', busy: 'busy', over: 'over' };
</script>

<svelte:head>
	<title>到柜日历 — 海运在途</title>
</svelte:head>

<p class="text-muted small" style="margin:0 0 var(--space-2)">
	每格：<strong>到</strong> 当天预计到仓的柜数 · <strong>能卸</strong> 设置里的当天能力 · <strong>积压</strong> 当天卸不完、顺延到下一天的柜数。
	<span class="tag tag-amber">黄</span> 有积压，<span class="tag tag-red">红</span> 积压超过平均一天的量。ETA 已过还没收货的柜算在今天。点格子看是哪些柜。
	能力在 <a href="/transit/settings">设置</a> 里改。
</p>

{#if cal.length}
	<div class="table-card table-wrap">
		<table class="table cal">
			<thead>
				<tr>
					<th>日期</th>
					{#each cal as c}<th class="num">{c.warehouse}</th>{/each}
				</tr>
			</thead>
			<tbody>
				{#each cal[0].days as d, i}
					<tr class:weekend={['周六', '周日'].includes(weekday(d.day))}>
						<td class="nowrap">{md(d.day)} <span class="text-muted small">{weekday(d.day)}</span></td>
						{#each cal as c}
							{@const x = c.days[i]}
							<td
								class="num cell {LEVEL[x.level]}"
								class:picked={chosen?.warehouse === c.warehouse && chosen?.day === x.day}
								onclick={() => (chosen = x.arriving.length ? { warehouse: c.warehouse, day: x.day } : null)}
							>
								<span class:strong={x.arriving.length > 0}>到 {x.arriving.length}</span>
								<span class="text-muted"> / 能卸 {x.capacity}</span>
								{#if x.backlog}<div class="small">积压 {x.backlog}</div>{/if}
							</td>
						{/each}
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{:else}
	<p class="text-muted">所选仓库在日历范围内没有预计到柜。</p>
{/if}

{#if chosen && detail.length}
	<div class="section">
		<h2>{chosen.warehouse} · {md(chosen.day)} {weekday(chosen.day)} 到仓的柜</h2>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>柜号 / 装柜单</th><th>ETA</th><th>状态</th><th class="num">SKU</th><th class="num">箱</th><th class="num">件</th><th>备注</th></tr></thead>
				<tbody>
					{#each detail as c}
						<tr>
							<td class="nowrap"><a class="so" href="/transit/containers?q={encodeURIComponent(c.key)}">{c.container || '无柜号'}</a> <span class="text-muted small">{c.loading_order}</span></td>
							<td class:red={(c.days_left ?? 0) < 0}>{md(c.eta)}</td>
							<td>{c.status_name}</td>
							<td class="num">{c.sku_count}</td>
							<td class="num">{n(c.cases)}</td>
							<td class="num">{n(c.pieces)}</td>
							<td class="small">{c.note}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</div>
{/if}

<style>
	.cal td.cell {
		cursor: pointer;
		white-space: nowrap;
	}
	.cal td.cell.busy {
		background: var(--color-amber-100);
	}
	.cal td.cell.over {
		background: var(--color-red-100);
		color: var(--color-red);
	}
	.cal td.cell.picked {
		outline: 2px solid var(--color-accent);
		outline-offset: -2px;
	}
	.cal tr.weekend td:first-child {
		color: var(--color-neutral-700);
	}
	.strong {
		font-weight: 600;
	}
</style>
