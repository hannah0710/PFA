<script lang="ts">
	import { tr, picked, md, n, weekday } from '$lib/transit/state.svelte';
	import { i18n, t } from '$lib/i18n.svelte';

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
	<title>{t('到柜日历 — 海运在途', 'Arrival calendar — Ocean transit')}</title>
</svelte:head>

<p class="text-muted small" style="margin:0 0 var(--space-2)">
	{#if i18n.lang === 'zh'}
		每格：<strong>到</strong> 当天预计到仓的柜数 · <strong>能卸</strong> 设置里的当天能力 · <strong>积压</strong> 当天卸不完、顺延到下一天的柜数。
		<span class="tag tag-amber">黄</span> 有积压，<span class="tag tag-red">红</span> 积压超过平均一天的量。ETA 已过还没收货的柜算在今天。点格子看是哪些柜。
		能力在 <a href="/transit/settings">设置</a> 里改。
	{:else}
		Each cell: <strong>in</strong> containers expected that day · <strong>cap</strong> that day's capacity from Settings · <strong>backlog</strong> containers left over to the next day.
		<span class="tag tag-amber">amber</span> some backlog, <span class="tag tag-red">red</span> more than an average day's backlog. Containers past ETA and not yet received count today. Click a cell to see which containers.
		Change capacity in <a href="/transit/settings">Settings</a>.
	{/if}
</p>

{#if cal.length}
	<div class="table-card table-wrap">
		<table class="table cal">
			<thead>
				<tr>
					<th>{t('日期', 'Date')}</th>
					{#each cal as c}<th class="num">{c.warehouse}</th>{/each}
				</tr>
			</thead>
			<tbody>
				{#each cal[0].days as d, i}
					<tr class:weekend={[0, 6].includes(new Date(`${d.day}T00:00:00`).getDay())}>
						<td class="nowrap">{md(d.day)} <span class="text-muted small">{weekday(d.day)}</span></td>
						{#each cal as c}
							{@const x = c.days[i]}
							<td
								class="num cell {LEVEL[x.level]}"
								class:picked={chosen?.warehouse === c.warehouse && chosen?.day === x.day}
								onclick={() => (chosen = x.arriving.length ? { warehouse: c.warehouse, day: x.day } : null)}
							>
								<span class:strong={x.arriving.length > 0}>{t('到', 'in')} {x.arriving.length}</span>
								<span class="text-muted"> / {t('能卸', 'cap')} {x.capacity}</span>
								{#if x.backlog}<div class="small">{t('积压', 'backlog')} {x.backlog}</div>{/if}
							</td>
						{/each}
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{:else}
	<p class="text-muted">{t('所选仓库在日历范围内没有预计到柜。', 'No containers expected at the chosen warehouse in the calendar range.')}</p>
{/if}

{#if chosen && detail.length}
	<div class="section">
		<h2>{chosen.warehouse} · {md(chosen.day)} {weekday(chosen.day)}{t(' 到仓的柜', ': containers arriving')}</h2>
		<div class="table-card table-wrap">
			<table class="table">
				<thead><tr><th>{t('柜号 / 装柜单', 'Container / loading order')}</th><th>ETA</th><th>{t('状态', 'Status')}</th><th class="num">SKU</th><th class="num">{t('箱', 'Cases')}</th><th class="num">{t('件', 'Pcs')}</th><th>{t('备注', 'Note')}</th></tr></thead>
				<tbody>
					{#each detail as c}
						<tr>
							<td class="nowrap"><a class="so" href="/transit/containers?q={encodeURIComponent(c.key)}">{c.container || t('无柜号', 'No container no.')}</a> <span class="text-muted small">{c.loading_order}</span></td>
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
