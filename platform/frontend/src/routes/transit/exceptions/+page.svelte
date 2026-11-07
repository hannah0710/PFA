<script lang="ts">
	import { tr, picked, unassigned, SEVERITY } from '$lib/transit/state.svelte';
	import { t } from '$lib/i18n.svelte';
	import type { Group } from '$lib/api/transit';

	let r = $derived(tr.result!);
	let issues = $derived(r.issues.filter((i) => picked(i.warehouse || unassigned())));
	let hideLow = $state(false);

	let HELP = $derived<Record<Group, string>>({
		late: t(
			'In Transit 的柜，ETA 已过设置的宽限天数还没开始收货。确认是船期延误、在港未提，还是已到仓没在系统里收货。',
			'In Transit containers past their ETA by more than the grace days in Settings, with receiving not started. Check whether the ship is late, it sits at the port, or it arrived but was never received in the system.'
		),
		stuck: t(
			'收货中太久、ETA 早已过去的陈旧记录、门户标了收货异常、没有目的仓。多半要在门户里修正记录。',
			'Receiving too long, stale records long past ETA, a receiving problem flagged in the portal, or no destination warehouse. Usually the record needs fixing in the portal.'
		),
		orders: t(
			'柜上锁给客户订单的货，预计到仓比订单 Ship Date 晚，或离 Ship Date 太近；红色是已经赶不上 Ship / Cancel Date。',
			"Stock on a container locked to a customer order arrives after the order's Ship Date, or too close to it; red means it will miss the Ship / Cancel Date."
		),
		moved: t(
			'门户修改记录里有"目标仓库变更"的柜。原仓有订单锁在这个柜上的为高，这些订单的货不再去原仓，要改锁或调拨。详见调仓页。',
			'Containers whose portal change log has a "target warehouse change". High when old-warehouse orders are locked on it: their stock no longer goes there, so relock or transfer. See the Moves page.'
		)
	});
</script>

<svelte:head>
	<title>{t('异常 — 海运在途', 'Exceptions — Ocean transit')}</title>
</svelte:head>

<div class="toolbar">
	<label class="field"><input type="checkbox" bind:checked={hideLow} /> {t('隐藏低严重度', 'Hide low severity')}</label>
</div>

{#each Object.entries(r.groups) as [g, label]}
	{@const list = issues.filter((i) => i.group === g && (!hideLow || i.severity !== 'low'))}
	<div class="section">
		<h2>{label} <span class="text-muted small">{list.length}</span></h2>
		<p class="text-muted small" style="margin-top:0">{HELP[g as Group]}</p>
		{#if list.length}
			<div class="table-card table-wrap">
				<table class="table">
					<thead><tr><th>{t('严重度', 'Severity')}</th><th>{t('柜', 'Container')}</th><th>{t('仓库', 'Warehouse')}</th><th>{t('问题', 'Issue')}</th><th>{t('说明', 'Detail')}</th></tr></thead>
					<tbody>
						{#each list as i}
							<tr>
								<td><span class="tag {SEVERITY[i.severity].tag}">{SEVERITY[i.severity].label}</span></td>
								<td class="nowrap"><a class="so" href="/transit/containers?q={encodeURIComponent(i.key)}">{i.key}</a></td>
								<td>{i.warehouse || unassigned()}</td>
								<td>{i.title}</td>
								<td class="small"><div class="clamp" title={i.detail}>{i.detail}</div></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else}
			<p class="text-muted small">{t('没有。', 'None.')}</p>
		{/if}
	</div>
{/each}

<style>
	.clamp {
		display: -webkit-box;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		-webkit-box-orient: vertical;
		overflow: hidden;
		max-width: 460px;
	}
</style>
