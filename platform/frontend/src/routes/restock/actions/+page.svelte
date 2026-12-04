<script lang="ts">
	import { page } from '$app/state';
	import { restockApi, type Actions, type BossPreview } from '$lib/api/restock';
	import { rs, currentDay, changed, fmt, shortStamp, sourceName, startPendingFetch, startReleaseOrdersFetch } from '$lib/restock/state.svelte';
	import { t } from '$lib/i18n.svelte';

	const params = page.url.searchParams;
	let tabsOn = $state<string[]>(params.getAll('tab'));
	let whsOn = $state<string[]>(params.getAll('wh'));
	let showAll = $state(params.get('all') === '1');
	let onlyBoss = $state(params.get('only_boss') === '1');

	let data = $state<Actions | null>(null);
	let error = $state('');

	let pendingOpen = $state(false);
	let bossOpen = $state(false);
	let bossText = $state('');
	let preview = $state<BossPreview | null>(null);
	let bossBusy = $state(false);

	$effect(() => {
		rs.version;
		const d = currentDay();
		restockApi.actions(d).then((x) => {
			data = x;
			bossText = x.boss_text;
			error = '';
		}).catch((e) => (error = e.message));
	});

	function toggle(list: string[], value: string): string[] {
		return list.includes(value) ? list.filter((x) => x !== value) : [...list, value];
	}

	const urgent = (tier: string) => tier === 'P0' || tier === 'P1';

	let inWh = $derived(data ? data.rows.filter((r) => !whsOn.length || whsOn.includes(r.from)) : []);
	let tabCount = $derived(Object.fromEntries((rs.meta?.tabs ?? []).map((t) => [t.key, inWh.filter((r) => r.tab === t.key).length])));
	let filtered = $derived(
		inWh.filter((r) => (!tabsOn.length || tabsOn.includes(r.tab)) && (!onlyBoss || r.source !== '系统'))
	);
	let shown = $derived(showAll ? filtered : filtered.filter((r) => urgent(r.tier)));
	let hidden = $derived(filtered.length - shown.length);
	let pickedNames = $derived(
		(rs.meta?.warehouses ?? []).filter((w) => whsOn.includes(w.code)).map((w) => w.name).join(t('、', ', '))
	);

	async function doPreview() {
		if (!data) return;
		bossBusy = true;
		try {
			preview = await restockApi.bossPreview(data.day, bossText);
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			bossBusy = false;
		}
	}

	async function apply(text: string) {
		if (!data) return;
		bossBusy = true;
		try {
			await restockApi.bossApply(data.day, text);
			preview = null;
			bossOpen = false;
			if (text.trim()) {
				onlyBoss = true;
				showAll = true;
			}
			changed();
		} finally {
			bossBusy = false;
		}
	}
</script>

<svelte:head>
	<title>{t('操作清单 — 补货建议', 'Actions — Restock')}</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}

{#if data}
	<h2 style="font-size:22px;margin:0 0 4px">{t('操作清单', 'Actions')} · {data.day}</h2>
	<p class="text-muted small" style="margin:0 0 var(--space-3)">{t('默认只显示 P0 / P1。点「为什么」看计算过程。外部 adhoc 需求与系统建议冲突时以外部需求为准，外部需求一律 P0。', 'Only P0 / P1 by default. Click "Why" for the working. When an external ad-hoc request conflicts with the system, the request wins; external requests are always P0.')}</p>

	<div class="card" style="margin-bottom:var(--space-3)">
		<div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-3);flex-wrap:wrap">
			<div>
				<div class="card-kicker">{t('已下单待审核（online-manage · MY TRADING · Wait Auditing）', 'Ordered, awaiting audit (online-manage · MY TRADING · Wait Auditing)')}</div>
				<div class="small">
					{#if data.pending.pulled}
						{t(
							`${data.pending.orders} 张待审核订单已从建议里扣除：${data.pending.dropped} 条整条去掉，${data.pending.reduced} 条减少数量`,
							`${data.pending.orders} Wait Auditing orders deducted from the suggestions: ${data.pending.dropped} dropped, ${data.pending.reduced} reduced`
						)}
						<span class="text-muted">· {t('拉取于', 'pulled')} {shortStamp(data.pending.pulled_at)}</span>
					{:else}
						{t('这一天还没有拉待审核订单，昨天已经下单、还在审核的建议会重复出现。', "Wait Auditing orders aren't pulled for this day yet; suggestions ordered yesterday and still in audit will show again.")}
					{/if}
				</div>
			</div>
			<span style="display:inline-flex;gap:var(--space-2)">
				{#if data.pending.pulled && data.pending.lines?.length}
					<button class="btn btn-ghost" onclick={() => (pendingOpen = !pendingOpen)}>{pendingOpen ? t('收起', 'Close') : t('看明细', 'Details')}</button>
				{/if}
				<button class="btn" disabled={rs.job?.status === 'running'} onclick={() => data && startPendingFetch(data.day)}>{t('刷新待审核订单', 'Refresh Wait Auditing orders')}</button>
			</span>
		</div>
		{#if pendingOpen && data.pending.lines}
			<div class="table-card table-wrap" style="margin-top:var(--space-3)">
				<table class="table" style="min-width:820px">
					<thead><tr><th>{t('订单', 'Order')}</th><th>{t('类型', 'Type')}</th><th>{t('仓', 'Warehouse')}</th><th>Item</th><th class="num">{t('订单数量', 'Ordered')}</th><th class="num">{t('已扣除', 'Deducted')}</th><th>{t('扣在哪条建议上', 'Deducted from')}</th></tr></thead>
					<tbody>
						{#each data.pending.lines as l}
							<tr class:muted-row={!l.deducted}>
								<td class="so">{l.order}</td><td class="nowrap">{l.trade}</td><td class="nowrap">{l.warehouse}</td><td>{l.item}</td>
								<td class="num">{fmt(l.quantity)}</td><td class="num">{fmt(l.deducted)}</td>
								<td class="small">{l.matched.join(t('、', ', ')) || l.why}</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
	</div>

	<div class="card" style="margin-bottom:var(--space-3)">
		<div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-3);flex-wrap:wrap">
			<div>
				<div class="card-kicker">{t('释放对应的锁货单（LockStock）', 'Lock stock orders behind releases (LockStock)')}</div>
				<div class="small">
					{#if data.release_orders.pulled}
						{t(
							`已查 ${data.release_orders.codes} 个货号、${data.release_orders.orders} 张锁货单；每条释放的「原因」里写了从哪几张单释放（可释放 = 锁定 − 已转，按下单时间从早到晚）`,
							`Looked up ${data.release_orders.codes} codes, ${data.release_orders.orders} lock stock orders; each release's note says which orders to release from (releasable = locked − transferred, oldest order first)`
						)}
						<span class="text-muted">· {t('查于', 'looked up')} {shortStamp(data.release_orders.pulled_at)}</span>
					{:else}
						{t('还没查。点右边按钮，会按每条释放的货号找锁货单，算出从哪张单释放多少。', 'Not looked up yet. The button on the right finds the lock stock orders for each release and works out how much to release from each.')}
					{/if}
				</div>
			</div>
			<button class="btn" disabled={rs.job?.status === 'running'} onclick={() => data && startReleaseOrdersFetch(data.day)}>
				{data.release_orders.pulled ? t('重新查找释放订单', 'Find release orders again') : t('查找释放订单', 'Find release orders')}
			</button>
		</div>
	</div>

	<div class="card" style="margin-bottom:var(--space-3)">
		<div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-3);flex-wrap:wrap">
			<div>
				<div class="card-kicker">{t('外部 adhoc 需求', 'External ad-hoc requests')}</div>
				<div class="small">{data.boss_text ? t(`已应用 ${data.boss_lines} 条`, `${data.boss_lines} lines applied`) : t('粘贴收到的需求原文，合并进清单', 'Paste the request as received to merge it into the list')}</div>
			</div>
			<button class="btn btn-ghost" onclick={() => (bossOpen = !bossOpen)}>{bossOpen ? t('收起', 'Close') : t('编辑', 'Edit')}</button>
		</div>
		{#if bossOpen}
			<textarea class="input" style="margin-top:var(--space-3)" bind:value={bossText} placeholder={'Ethel仓释放\n89156 2400PC\n69341 10CS\n\n洛杉矶锁定库存转电商仓\n89579 30PC‼️'}></textarea>
			<div style="display:flex;gap:var(--space-2);margin-top:var(--space-2);flex-wrap:wrap">
				<button class="btn" disabled={bossBusy || !bossText.trim()} onclick={doPreview}>{t('解析预览', 'Parse and preview')}</button>
				{#if data.boss_text}<button class="btn btn-ghost" disabled={bossBusy} onclick={() => apply('')}>{t('清除外部需求', 'Clear external requests')}</button>{/if}
			</div>
		{/if}

		{#if preview}
			<div style="margin-top:var(--space-4)">
				{#if preview.errors.length}
					<div class="banner error">
						<b>{t(`${preview.errors.length} 行没有识别：`, `${preview.errors.length} lines not understood:`)}</b>
						<ul style="margin:4px 0 0;padding-left:18px">
							{#each preview.errors as e}<li>{t(`第 ${e.line} 行「${e.text}」：`, `Line ${e.line} "${e.text}": `)}{e.why}</li>{/each}
						</ul>
					</div>
				{/if}
				<div class="small" style="margin-bottom:var(--space-2)">{t(`识别出 ${preview.lines.length} 条。确认无误后点「应用」，合并进 ${preview.day} 的操作清单。`, `${preview.lines.length} lines understood. Once they look right, click "Apply" to merge them into the ${preview.day} actions.`)}</div>
				<div class="table-card table-wrap">
					<table class="table" style="min-width:860px">
						<thead><tr><th>{t('行', 'Line')}</th><th>{t('原文', 'Text')}</th><th>{t('仓', 'Warehouse')}</th><th>{t('操作', 'Operation')}</th><th>{t('匹配到', 'Matched')}</th><th class="num">{t('件', 'Pcs')}</th><th class="num">{t('箱', 'Cases')}</th><th>{t('紧急', 'Urgent')}</th><th>{t('和系统比', 'Vs. system')}</th></tr></thead>
						<tbody>
							{#each preview.lines as l}
								<tr>
									<td class="text-muted">{l.line_no}</td><td>{l.text}</td><td>{l.warehouse}</td><td>{l.operation}</td>
									<td><span class="code">{l.code}</span></td>
									<td class="num">{fmt(l.quantity)}</td><td class="num">{fmt(l.cases)}</td><td>{l.urgent ? '‼️' : ''}</td>
									<td class="small">
										{#if l.note}<span class={l.note.includes('请写') || l.note.includes('write the') ? 'red' : 'note'}>{l.note}</span>
										{:else if l.source === '外部'}<span class="text-muted">{t('系统没有这条，新增', 'Not in the system: added')}</span>
										{:else}<span class="text-muted">{t('数量相同', 'Same quantity')}</span>{/if}
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				<div style="display:flex;gap:var(--space-2);margin-top:var(--space-2)">
					<button class="btn" disabled={bossBusy} onclick={() => apply(bossText)}>{t('应用', 'Apply')}</button>
					<button class="btn btn-ghost" onclick={() => (preview = null)}>{t('取消', 'Cancel')}</button>
				</div>
			</div>
		{/if}
	</div>

	<div class="toolbar" style="margin-bottom:var(--space-2)">
		<span class="small">{t('仓库（可多选）', 'Warehouses (any)')}</span>
		<span class="pills">
			<button class:on={!whsOn.length} onclick={() => (whsOn = [])}>{t('全部仓库', 'All warehouses')}</button>
			{#each rs.meta?.warehouses ?? [] as w}
				<button class:on={whsOn.includes(w.code)} onclick={() => (whsOn = toggle(whsOn, w.code))}>{w.name}</button>
			{/each}
		</span>
		{#if pickedNames}<span class="text-muted small">{t(`只看从 ${pickedNames} 出的操作`, `Only operations out of ${pickedNames}`)}</span>{/if}
	</div>
	<div class="toolbar">
		<span class="small">{t('操作（可多选）', 'Operations (any)')}</span>
		<span class="pills">
			<button class:on={!tabsOn.length} onclick={() => (tabsOn = [])}>{t('全部操作', 'All operations')}</button>
			{#each rs.meta?.tabs ?? [] as tab}
				<button class:on={tabsOn.includes(tab.key)} onclick={() => (tabsOn = toggle(tabsOn, tab.key))}>{tab.label}<span class="n">{tabCount[tab.key]}</span></button>
			{/each}
		</span>
		<span style="margin-left:auto;display:inline-flex;gap:var(--space-2);flex-wrap:wrap">
			<button class="btn btn-ghost" onclick={() => (showAll = !showAll)}>{showAll ? t('只看 P0/P1', 'P0/P1 only') : t(`显示全部${hidden ? `（还有 ${hidden} 条）` : ''}`, `Show all${hidden ? ` (${hidden} more)` : ''}`)}</button>
			<button class="btn btn-ghost" onclick={() => (onlyBoss = !onlyBoss)}>{onlyBoss ? t('显示全部来源', 'All sources') : t('只看外部需求', 'External requests only')}</button>
			<a class="btn" href={restockApi.exportListUrl(data.day, { wh: whsOn, tab: tabsOn, all: showAll, onlyBoss })} title={t(`只导出下面表格里显示的 ${shown.length} 条`, `Exports just the ${shown.length} rows shown below`)}>{t(`导出当前清单（${shown.length} 条）`, `Export this list (${shown.length})`)}</a>
			<a class="btn btn-ghost" href={restockApi.exportUrl(data.day)} title={t('全部建议和所有工作表', 'Every suggestion and every sheet')}>{t('导出完整 Excel', 'Export full Excel')}</a>
		</span>
	</div>

	{#if shown.length}
		<div class="table-card table-wrap">
			<table class="table" style="min-width:1080px">
				<thead>
					<tr>
						<th></th><th>{t('商品', 'Product')}</th><th>{t('操作', 'Operation')}</th><th>{t('优先级', 'Priority')}</th><th class="num">{t('排名', 'Rank')}</th><th>{t('从 → 到', 'From → to')}</th>
						<th class="num">{t('件', 'Pcs')}</th><th class="num">{t('箱', 'Cases')}</th><th>{t('来源', 'Source')}</th><th>{t('原因', 'Reason')}</th>
					</tr>
				</thead>
				<tbody>
					{#each shown as r, i (i + r.code + r.action + r.from)}
						<tr style="vertical-align:top">
							<td>{#if r.thumb}<img class="thumb" src={r.thumb} alt="" loading="lazy" />{/if}</td>
							<td style="max-width:260px">
								<span class="code">{r.code}</span><span class="desc">{r.name}</span>
								{#if r.status && r.status !== t('正常', 'Normal')}<span class="note">{r.status}</span>{/if}
							</td>
							<td class="nowrap">{r.zh}</td>
							<td><span class="tier tier-{r.tier}">{r.tier}</span></td>
							<td class="num">{fmt(r.sales_rank)}</td>
							<td class="nowrap">{r.from} → {r.to}</td>
							<td class="num">
								<b>{fmt(r.quantity)}</b>
								{#if r.system_quantity !== null && r.system_quantity !== r.quantity}<div class="text-muted small"><s>{fmt(r.system_quantity)}</s></div>{/if}
							</td>
							<td class="num">{fmt(r.cases)}</td>
							<td><span class="src src-{r.source}">{sourceName(r.source)}</span></td>
							<td style="min-width:220px">
								{#if r.note}<div class="note">{r.note}</div>{/if}
								{#if r.listing}<div class="note">{r.listing}</div>{/if}
								<details class="why">
									<summary>{t('为什么', 'Why')}</summary>
									<div class="box">
										<div>{r.reason}</div>
										{#if r.details.length}
											<dl>{#each r.details as [k, v]}<dt>{k}</dt><dd>{v}</dd>{/each}</dl>
										{/if}
										{#if r.basis}<div class="text-muted" style="margin-top:4px">{t('需求依据：', 'Demand basis: ')}{r.basis} · {t('状态：', 'status: ')}{r.status}</div>{/if}
									</div>
								</details>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<div class="text-muted" style="padding:40px 0;text-align:center">
			{!showAll && hidden ? t('所选范围里没有 P0/P1，点「显示全部」看其余。', 'No P0/P1 in this selection; click "Show all" for the rest.') : t('所选范围今天没有建议。', 'No suggestions in this selection today.')}
		</div>
	{/if}
{:else if !error}
	<div class="text-muted" style="padding:60px 0;text-align:center">{t('计算中…', 'Computing…')}</div>
{/if}
