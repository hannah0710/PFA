<script lang="ts">
	import { goto } from '$app/navigation';
	import { restockApi, type HistoryDay, type PullEntry } from '$lib/api/restock';
	import { rs, changed } from '$lib/restock/state.svelte';

	let rows = $state<HistoryDay[]>([]);
	let open = $state<string | null>(null);

	$effect(() => {
		rs.version;
		restockApi.history().then((x) => (rows = x));
	});

	function go(day: string, path: string) {
		rs.day = day;
		changed();
		goto(path);
	}

	function time(iso: string): string {
		return new Date(iso).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
	}

	function what(p: PullEntry): string {
		if (p.kind === '全量拉取') return `${p.rows ?? '?'} 个商品，待审核订单 ${p.pending_orders ?? 0} 张`;
		if (p.kind === '刷新待审核订单') return `待审核订单 ${p.pending_orders ?? 0} 张，商品主数据已更新`;
		if (p.kind === '查找释放订单') return `${p.codes ?? 0} 个货号，${p.orders ?? 0} 张锁货单`;
		if (p.kind === '外部需求') return p.action === '清除' ? '已清除' : `更新为 ${p.lines ?? 0} 条`;
		return '';
	}
</script>

<svelte:head>
	<title>历史 — 补货建议</title>
</svelte:head>

<h2 style="font-size:22px;margin:0 0 4px">历史</h2>
<p class="text-muted small" style="margin:0 0 var(--space-3)">
	每天拉取的原始数据都保留着，可以随时打开某一天，按当时的参数（或当前参数）重新计算。同一天拉了多次、刷新过待审核订单、改过外部需求，每一次都记在「拉取记录」里；被覆盖的旧数据也压缩保存在当天文件夹的 history/ 里（2026-10-16 起）。
</p>

<div class="table-card table-wrap">
	<table class="table" style="min-width:720px">
		<thead><tr><th>日期</th><th>参数</th><th>外部需求</th><th>拉取记录</th><th></th></tr></thead>
		<tbody>
			{#each rows as r (r.day)}
				<tr style="vertical-align:top">
					<td><b>{r.day}</b></td>
					<td>{r.snapshot ? '有当时的参数快照' : '按当前参数'}</td>
					<td>{r.boss ? '有' : ''}</td>
					<td class="small">
						{#if r.pulls.length}
							<button class="btn btn-ghost" style="padding:2px 8px" onclick={() => (open = open === r.day ? null : r.day)}>
								{r.pulls.length} 次 · {r.pulls.map((p) => time(p.at)).join('、')}
							</button>
							{#if open === r.day}
								<div style="margin-top:4px">
									{#each r.pulls as p}
										<div>{time(p.at)} <b>{p.kind}</b>：{what(p)}{p.replaced ? '（之前的数据已存档）' : ''}</div>
									{/each}
								</div>
							{/if}
						{:else}
							<span class="text-muted">—</span>
						{/if}
					</td>
					<td class="nowrap">
						<a href="/restock" onclick={(e) => { e.preventDefault(); go(r.day, '/restock'); }}>概览</a> ·
						<a href="/restock/actions" onclick={(e) => { e.preventDefault(); go(r.day, '/restock/actions'); }}>操作清单</a> ·
						<a href={restockApi.exportUrl(r.day)}>导出</a>
					</td>
				</tr>
			{/each}
		</tbody>
	</table>
</div>
