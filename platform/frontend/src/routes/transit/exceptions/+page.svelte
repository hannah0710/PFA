<script lang="ts">
	import { tr, picked, SEVERITY } from '$lib/transit/state.svelte';
	import type { Group } from '$lib/api/transit';

	let r = $derived(tr.result!);
	let issues = $derived(r.issues.filter((i) => picked(i.warehouse || '未指定仓')));
	let hideLow = $state(false);

	const HELP: Record<Group, string> = {
		late: 'In Transit 的柜，ETA 已过设置的宽限天数还没开始收货。确认是船期延误、在港未提，还是已到仓没在系统里收货。',
		stuck: '收货中太久、ETA 早已过去的陈旧记录、门户标了收货异常、没有目的仓。多半要在门户里修正记录。',
		orders: '柜上锁给客户订单的货，预计到仓比订单 Ship Date 晚，或离 Ship Date 太近；红色是已经赶不上 Ship / Cancel Date。',
		moved: '门户修改记录里有"目标仓库变更"的柜。原仓有订单锁在这个柜上的为高，这些订单的货不再去原仓，要改锁或调拨。详见调仓页。'
	};
</script>

<svelte:head>
	<title>异常 — 海运在途</title>
</svelte:head>

<div class="toolbar">
	<label class="field"><input type="checkbox" bind:checked={hideLow} /> 隐藏低严重度</label>
</div>

{#each Object.entries(r.groups) as [g, label]}
	{@const list = issues.filter((i) => i.group === g && (!hideLow || i.severity !== 'low'))}
	<div class="section">
		<h2>{label} <span class="text-muted small">{list.length}</span></h2>
		<p class="text-muted small" style="margin-top:0">{HELP[g as Group]}</p>
		{#if list.length}
			<div class="table-card table-wrap">
				<table class="table">
					<thead><tr><th>严重度</th><th>柜</th><th>仓库</th><th>问题</th><th>说明</th></tr></thead>
					<tbody>
						{#each list as i}
							<tr>
								<td><span class="tag {SEVERITY[i.severity].tag}">{SEVERITY[i.severity].label}</span></td>
								<td class="nowrap"><a class="so" href="/transit/containers?q={encodeURIComponent(i.key)}">{i.key}</a></td>
								<td>{i.warehouse || '未指定仓'}</td>
								<td>{i.title}</td>
								<td class="small"><div class="clamp" title={i.detail}>{i.detail}</div></td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{:else}
			<p class="text-muted small">没有。</p>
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
