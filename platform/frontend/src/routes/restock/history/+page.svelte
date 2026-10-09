<script lang="ts">
	import { goto } from '$app/navigation';
	import { restockApi } from '$lib/api/restock';
	import { rs, changed } from '$lib/restock/state.svelte';

	let rows = $state<{ day: string; snapshot: boolean; boss: boolean }[]>([]);

	$effect(() => {
		rs.version;
		restockApi.history().then((x) => (rows = x));
	});

	function open(day: string, path: string) {
		rs.day = day;
		changed();
		goto(path);
	}
</script>

<svelte:head>
	<title>历史 — 补货建议</title>
</svelte:head>

<h2 style="font-size:22px;margin:0 0 4px">历史</h2>
<p class="text-muted small" style="margin:0 0 var(--space-3)">每天拉取的原始数据都保留着，可以随时打开某一天，按当时的参数（或当前参数）重新计算。</p>

<div class="table-card table-wrap">
	<table class="table" style="min-width:560px">
		<thead><tr><th>日期</th><th>参数</th><th>外部需求</th><th></th></tr></thead>
		<tbody>
			{#each rows as r}
				<tr>
					<td><b>{r.day}</b></td>
					<td>{r.snapshot ? '有当时的参数快照' : '按当前参数'}</td>
					<td>{r.boss ? '有' : ''}</td>
					<td class="nowrap">
						<a href="/restock" onclick={(e) => { e.preventDefault(); open(r.day, '/restock'); }}>概览</a> ·
						<a href="/restock/actions" onclick={(e) => { e.preventDefault(); open(r.day, '/restock/actions'); }}>操作清单</a> ·
						<a href={restockApi.exportUrl(r.day)}>导出</a>
					</td>
				</tr>
			{/each}
		</tbody>
	</table>
</div>
