<script lang="ts">
	import { goto } from '$app/navigation';
	import { restockApi, type HistoryDay, type PullEntry } from '$lib/api/restock';
	import { rs, changed } from '$lib/restock/state.svelte';
	import { locale, t } from '$lib/i18n.svelte';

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
		return new Date(iso).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
	}

	// The log saves its kind and action in Chinese; they're its keys.
	const KIND_EN: Record<string, string> = {
		全量拉取: 'Full pull',
		刷新待审核订单: 'Wait Auditing refresh',
		查找释放订单: 'Release order lookup',
		外部需求: 'External requests'
	};

	function what(p: PullEntry): string {
		if (p.kind === '全量拉取')
			return t(`${p.rows ?? '?'} 个商品，待审核订单 ${p.pending_orders ?? 0} 张`, `${p.rows ?? '?'} products, ${p.pending_orders ?? 0} Wait Auditing orders`);
		if (p.kind === '刷新待审核订单')
			return t(`待审核订单 ${p.pending_orders ?? 0} 张，商品主数据已更新`, `${p.pending_orders ?? 0} Wait Auditing orders; product master updated`);
		if (p.kind === '查找释放订单') return t(`${p.codes ?? 0} 个货号，${p.orders ?? 0} 张锁货单`, `${p.codes ?? 0} codes, ${p.orders ?? 0} lock stock orders`);
		if (p.kind === '外部需求') return p.action === '清除' ? t('已清除', 'cleared') : t(`更新为 ${p.lines ?? 0} 条`, `set to ${p.lines ?? 0} lines`);
		return '';
	}
</script>

<svelte:head>
	<title>{t('历史 — 补货建议', 'History — Restock')}</title>
</svelte:head>

<h2 style="font-size:22px;margin:0 0 4px">{t('历史', 'History')}</h2>
<p class="text-muted small" style="margin:0 0 var(--space-3)">
	{t(
		'每天拉取的原始数据都保留着，可以随时打开某一天，按当时的参数（或当前参数）重新计算。同一天拉了多次、刷新过待审核订单、改过外部需求，每一次都记在「拉取记录」里；被覆盖的旧数据也压缩保存在当天文件夹的 history/ 里（2026-10-16 起）。',
		"Every day's raw pull is kept: open any day and recompute it with that day's settings (or the current ones). Each extra pull, Wait Auditing refresh or external-request change on a day is logged under \"Pulls\"; data it replaced is kept compressed in that day's history/ folder (since 2026-10-16)."
	)}
</p>

<div class="table-card table-wrap">
	<table class="table" style="min-width:720px">
		<thead><tr><th>{t('日期', 'Date')}</th><th>{t('参数', 'Settings')}</th><th>{t('外部需求', 'External requests')}</th><th>{t('拉取记录', 'Pulls')}</th><th></th></tr></thead>
		<tbody>
			{#each rows as r (r.day)}
				<tr style="vertical-align:top">
					<td><b>{r.day}</b></td>
					<td>{r.snapshot ? t('有当时的参数快照', "That day's snapshot") : t('按当前参数', 'Current settings')}</td>
					<td>{r.boss ? t('有', 'Yes') : ''}</td>
					<td class="small">
						{#if r.pulls.length}
							<button class="btn btn-ghost" style="padding:2px 8px" onclick={() => (open = open === r.day ? null : r.day)}>
								{t(`${r.pulls.length} 次`, `${r.pulls.length}×`)} · {r.pulls.map((p) => time(p.at)).join(t('、', ', '))}
							</button>
							{#if open === r.day}
								<div style="margin-top:4px">
									{#each r.pulls as p}
										<div>{time(p.at)} <b>{t(p.kind, KIND_EN[p.kind] ?? p.kind)}</b>{t('：', ': ')}{what(p)}{p.replaced ? t('（之前的数据已存档）', ' (earlier data archived)') : ''}</div>
									{/each}
								</div>
							{/if}
						{:else}
							<span class="text-muted">—</span>
						{/if}
					</td>
					<td class="nowrap">
						<a href="/restock" onclick={(e) => { e.preventDefault(); go(r.day, '/restock'); }}>{t('概览', 'Overview')}</a> ·
						<a href="/restock/actions" onclick={(e) => { e.preventDefault(); go(r.day, '/restock/actions'); }}>{t('操作清单', 'Actions')}</a> ·
						<a href={restockApi.exportUrl(r.day)}>{t('导出', 'Export')}</a>
					</td>
				</tr>
			{/each}
		</tbody>
	</table>
</div>
