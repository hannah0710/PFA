<script lang="ts">
	import { page } from '$app/state';
	import { restockApi, type Actions, type BossPreview } from '$lib/api/restock';
	import { rs, currentDay, changed, fmt, startPendingFetch, startReleaseOrdersFetch } from '$lib/restock/state.svelte';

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

	const urgent = (t: string) => t === 'P0' || t === 'P1';

	let inWh = $derived(data ? data.rows.filter((r) => !whsOn.length || whsOn.includes(r.from)) : []);
	let tabCount = $derived(Object.fromEntries((rs.meta?.tabs ?? []).map((t) => [t.key, inWh.filter((r) => r.tab === t.key).length])));
	let filtered = $derived(
		inWh.filter((r) => (!tabsOn.length || tabsOn.includes(r.tab)) && (!onlyBoss || r.source !== '系统'))
	);
	let shown = $derived(showAll ? filtered : filtered.filter((r) => urgent(r.tier)));
	let hidden = $derived(filtered.length - shown.length);
	let pickedNames = $derived(
		(rs.meta?.warehouses ?? []).filter((w) => whsOn.includes(w.code)).map((w) => w.name).join('、')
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
	<title>操作清单 — 补货建议</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}

{#if data}
	<h2 style="font-size:22px;margin:0 0 4px">操作清单 · {data.day}</h2>
	<p class="text-muted small" style="margin:0 0 var(--space-3)">默认只显示 P0 / P1。点「为什么」看计算过程。外部 adhoc 需求与系统建议冲突时以外部需求为准，外部需求一律 P0。</p>

	<div class="card" style="margin-bottom:var(--space-3)">
		<div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-3);flex-wrap:wrap">
			<div>
				<div class="card-kicker">已下单待审核（online-manage · MY TRADING · Wait Auditing）</div>
				<div class="small">
					{#if data.pending.pulled}
						{data.pending.orders} 张待审核订单已从建议里扣除：{data.pending.dropped} 条整条去掉，{data.pending.reduced} 条减少数量
						<span class="text-muted">· 拉取于 {new Date(data.pending.pulled_at ?? '').toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}</span>
					{:else}
						这一天还没有拉待审核订单，昨天已经下单、还在审核的建议会重复出现。
					{/if}
				</div>
			</div>
			<span style="display:inline-flex;gap:var(--space-2)">
				{#if data.pending.pulled && data.pending.lines?.length}
					<button class="btn btn-ghost" onclick={() => (pendingOpen = !pendingOpen)}>{pendingOpen ? '收起' : '看明细'}</button>
				{/if}
				<button class="btn" disabled={rs.job?.status === 'running'} onclick={() => data && startPendingFetch(data.day)}>刷新待审核订单</button>
			</span>
		</div>
		{#if pendingOpen && data.pending.lines}
			<div class="table-card table-wrap" style="margin-top:var(--space-3)">
				<table class="table" style="min-width:820px">
					<thead><tr><th>订单</th><th>类型</th><th>仓</th><th>Item</th><th class="num">订单数量</th><th class="num">已扣除</th><th>扣在哪条建议上</th></tr></thead>
					<tbody>
						{#each data.pending.lines as l}
							<tr class:muted-row={!l.deducted}>
								<td class="so">{l.order}</td><td class="nowrap">{l.trade}</td><td class="nowrap">{l.warehouse}</td><td>{l.item}</td>
								<td class="num">{fmt(l.quantity)}</td><td class="num">{fmt(l.deducted)}</td>
								<td class="small">{l.matched.join('、') || l.why}</td>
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
				<div class="card-kicker">释放对应的锁货单（LockStock）</div>
				<div class="small">
					{#if data.release_orders.pulled}
						已查 {data.release_orders.codes} 个货号、{data.release_orders.orders} 张锁货单；每条释放的「原因」里写了从哪几张单释放（可释放 = 锁定 − 已转，按下单时间从早到晚）
						<span class="text-muted">· 查于 {new Date(data.release_orders.pulled_at ?? '').toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}</span>
					{:else}
						还没查。点右边按钮，会按每条释放的货号找锁货单，算出从哪张单释放多少。
					{/if}
				</div>
			</div>
			<button class="btn" disabled={rs.job?.status === 'running'} onclick={() => data && startReleaseOrdersFetch(data.day)}>
				{data.release_orders.pulled ? '重新查找释放订单' : '查找释放订单'}
			</button>
		</div>
	</div>

	<div class="card" style="margin-bottom:var(--space-3)">
		<div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-3);flex-wrap:wrap">
			<div>
				<div class="card-kicker">外部 adhoc 需求</div>
				<div class="small">{data.boss_text ? `已应用 ${data.boss_lines} 条` : '粘贴收到的需求原文，合并进清单'}</div>
			</div>
			<button class="btn btn-ghost" onclick={() => (bossOpen = !bossOpen)}>{bossOpen ? '收起' : '编辑'}</button>
		</div>
		{#if bossOpen}
			<textarea class="input" style="margin-top:var(--space-3)" bind:value={bossText} placeholder={'Ethel仓释放\n89156 2400PC\n\n洛杉矶锁定库存转电商仓\n89579 30PC‼️'}></textarea>
			<div style="display:flex;gap:var(--space-2);margin-top:var(--space-2);flex-wrap:wrap">
				<button class="btn" disabled={bossBusy || !bossText.trim()} onclick={doPreview}>解析预览</button>
				{#if data.boss_text}<button class="btn btn-ghost" disabled={bossBusy} onclick={() => apply('')}>清除外部需求</button>{/if}
			</div>
		{/if}

		{#if preview}
			<div style="margin-top:var(--space-4)">
				{#if preview.errors.length}
					<div class="banner error">
						<b>{preview.errors.length} 行没有识别：</b>
						<ul style="margin:4px 0 0;padding-left:18px">
							{#each preview.errors as e}<li>第 {e.line} 行「{e.text}」：{e.why}</li>{/each}
						</ul>
					</div>
				{/if}
				<div class="small" style="margin-bottom:var(--space-2)">识别出 {preview.lines.length} 条。确认无误后点「应用」，合并进 {preview.day} 的操作清单。</div>
				<div class="table-card table-wrap">
					<table class="table" style="min-width:860px">
						<thead><tr><th>行</th><th>原文</th><th>仓</th><th>操作</th><th>匹配到</th><th class="num">件</th><th class="num">箱</th><th>紧急</th><th>和系统比</th></tr></thead>
						<tbody>
							{#each preview.lines as l}
								<tr>
									<td class="text-muted">{l.line_no}</td><td>{l.text}</td><td>{l.warehouse}</td><td>{l.operation}</td>
									<td><span class="code">{l.code}</span></td>
									<td class="num">{fmt(l.quantity)}</td><td class="num">{fmt(l.cases)}</td><td>{l.urgent ? '‼️' : ''}</td>
									<td class="small">
										{#if l.note}<span class={l.note.includes('请写') ? 'red' : 'note'}>{l.note}</span>
										{:else if l.source === '外部'}<span class="text-muted">系统没有这条，新增</span>
										{:else}<span class="text-muted">数量相同</span>{/if}
									</td>
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				<div style="display:flex;gap:var(--space-2);margin-top:var(--space-2)">
					<button class="btn" disabled={bossBusy} onclick={() => apply(bossText)}>应用</button>
					<button class="btn btn-ghost" onclick={() => (preview = null)}>取消</button>
				</div>
			</div>
		{/if}
	</div>

	<div class="toolbar" style="margin-bottom:var(--space-2)">
		<span class="small">仓库（可多选）</span>
		<span class="pills">
			<button class:on={!whsOn.length} onclick={() => (whsOn = [])}>全部仓库</button>
			{#each rs.meta?.warehouses ?? [] as w}
				<button class:on={whsOn.includes(w.code)} onclick={() => (whsOn = toggle(whsOn, w.code))}>{w.name}</button>
			{/each}
		</span>
		{#if pickedNames}<span class="text-muted small">只看从 {pickedNames} 出的操作</span>{/if}
	</div>
	<div class="toolbar">
		<span class="small">操作（可多选）</span>
		<span class="pills">
			<button class:on={!tabsOn.length} onclick={() => (tabsOn = [])}>全部操作</button>
			{#each rs.meta?.tabs ?? [] as t}
				<button class:on={tabsOn.includes(t.key)} onclick={() => (tabsOn = toggle(tabsOn, t.key))}>{t.label}<span class="n">{tabCount[t.key]}</span></button>
			{/each}
		</span>
		<span style="margin-left:auto;display:inline-flex;gap:var(--space-2);flex-wrap:wrap">
			<button class="btn btn-ghost" onclick={() => (showAll = !showAll)}>{showAll ? '只看 P0/P1' : `显示全部${hidden ? `（还有 ${hidden} 条）` : ''}`}</button>
			<button class="btn btn-ghost" onclick={() => (onlyBoss = !onlyBoss)}>{onlyBoss ? '显示全部来源' : '只看外部需求'}</button>
			<a class="btn" href={restockApi.exportListUrl(data.day, { wh: whsOn, tab: tabsOn, all: showAll, onlyBoss })} title="只导出下面表格里显示的 {shown.length} 条">导出当前清单（{shown.length} 条）</a>
			<a class="btn btn-ghost" href={restockApi.exportUrl(data.day)} title="全部建议和所有工作表">导出完整 Excel</a>
		</span>
	</div>

	{#if shown.length}
		<div class="table-card table-wrap">
			<table class="table" style="min-width:1080px">
				<thead>
					<tr>
						<th></th><th>商品</th><th>操作</th><th>优先级</th><th class="num">排名</th><th>从 → 到</th>
						<th class="num">件</th><th class="num">箱</th><th>来源</th><th>原因</th>
					</tr>
				</thead>
				<tbody>
					{#each shown as r, i (i + r.code + r.action + r.from)}
						<tr style="vertical-align:top">
							<td>{#if r.thumb}<img class="thumb" src={r.thumb} alt="" loading="lazy" />{/if}</td>
							<td style="max-width:260px">
								<span class="code">{r.code}</span><span class="desc">{r.name}</span>
								{#if r.status && r.status !== '正常'}<span class="note">{r.status}</span>{/if}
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
							<td><span class="src src-{r.source}">{r.source}</span></td>
							<td style="min-width:220px">
								{#if r.note}<div class="note">{r.note}</div>{/if}
								{#if r.listing}<div class="note">{r.listing}</div>{/if}
								<details class="why">
									<summary>为什么</summary>
									<div class="box">
										<div>{r.reason}</div>
										{#if r.details.length}
											<dl>{#each r.details as [k, v]}<dt>{k}</dt><dd>{v}</dd>{/each}</dl>
										{/if}
										{#if r.basis}<div class="text-muted" style="margin-top:4px">需求依据：{r.basis} · 状态：{r.status}</div>{/if}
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
			所选范围{!showAll && hidden ? '里没有 P0/P1，点「显示全部」看其余' : '今天没有建议'}。
		</div>
	{/if}
{:else if !error}
	<div class="text-muted" style="padding:60px 0;text-align:center">计算中…</div>
{/if}
