<script lang="ts">
	import { onMount } from 'svelte';
	import { api } from '$lib/api/fulfillment';
	import { ff, load, md, n } from '$lib/fulfillment/state.svelte';

	let text = $state('');
	let saved = $state('');
	let saving = $state(false);
	let note = $state('');
	let open = $state<string | null>(null);
	let showList = $state(false);

	let r = $derived(ff.result!);

	onMount(async () => {
		const a = await api.arrived(ff.warehouse);
		text = saved = a.text;
		showList = !a.text;
	});

	async function save() {
		saving = true;
		try {
			const a = await api.saveArrived(ff.warehouse, text);
			saved = a.text;
			note = a.errors.length
				? `已保存 ${a.entries} 行；${a.errors.length} 行没认出柜号或装柜单号：${a.errors.map((e) => `第 ${e.line} 行「${e.text}」`).join('、')}`
				: a.entries
					? `已保存 ${a.entries} 行。`
					: '已清空，改回按 ETA 判断。';
			await load();
		} finally {
			saving = false;
		}
	}
</script>

<svelte:head>
	<title>到柜 + 提柜顺序 — 履约建议</title>
</svelte:head>

<div class="card" style="margin-bottom:var(--space-4)">
	<div style="display:flex;justify-content:space-between;align-items:center;gap:var(--space-3);flex-wrap:wrap">
		<div>
			<div class="card-kicker">已到柜</div>
			{#if r.arrived.mode === 'list'}
				<div>按粘贴的清单：{r.arrived.entries} 行，{r.arrived.count} 个柜算已到。</div>
			{:else}
				<div>没有粘贴清单，按「ETA 已过{r.arrived.grace_days ? `或在 ${r.arrived.grace_days} 天内` : ''}、还没收货」：{r.arrived.count} 个柜算已到。</div>
			{/if}
			{#if r.arrived.unmatched.length}
				<div class="text-muted small">清单里有 {r.arrived.unmatched.length} 个柜在本次数据里没有锁货记录（排在最后、灰显）。</div>
			{/if}
		</div>
		<button class="btn btn-ghost" onclick={() => (showList = !showList)}>{showList ? '收起' : '编辑已到柜清单'}</button>
	</div>
	{#if showList}
		<p class="text-muted small" style="margin:var(--space-3) 0 var(--space-2)">
			每行一个柜号（CSGU6408156）或装柜单号（2026United-155、United-155、2026年MT-171），可带到港日期。可以直接从 Excel 复制两三列粘贴。粘贴后只认清单里的柜；清空则改回按 ETA 判断。
		</p>
		<textarea class="input" bind:value={text} placeholder={'CSGU6408156\t2026-09-24\nUnited-161\t10/3\n2026MT-171'}></textarea>
		<div style="display:flex;gap:var(--space-2);align-items:center;margin-top:var(--space-2);flex-wrap:wrap">
			<button class="btn" disabled={saving || text === saved} onclick={save}>保存并重算</button>
			{#if text}<button class="btn btn-ghost" onclick={() => (text = '')}>清空</button>{/if}
			{#if note}<span class="small">{note}</span>{/if}
		</div>
	{/if}
</div>

<p class="text-muted small" style="margin:0 0 var(--space-2)">
	{r.sort === 'ship_date'
		? '按订单 Ship Date 从早到晚，依次加入这些订单需要的柜；同一天先提依赖订单多的柜。'
		: '按柜上大客户订单的最早 Cancel Date 排，越紧急越先提；相同时看最早 Ship Date。'}
	点一行看柜里的 SKU。
</p>

<div class="table-card table-wrap">
	<table class="table" style="min-width:1080px">
		<thead>
			<tr>
				<th>顺序</th><th>柜号 / 装柜单号</th><th>ETA</th><th>到港</th><th class="num">依赖订单</th>
				<th>涉及客户（单数 / 最早 Ship）</th><th class="num">新增可履约</th><th class="num">累计</th><th>关联订单</th>
			</tr>
		</thead>
		<tbody>
			{#each r.pickup as p (p.key)}
				<tr class:muted-row={p.kind !== 'pick'} style="cursor:pointer;vertical-align:top" onclick={() => (open = open === p.key ? null : p.key)}>
					<td>{p.seq ?? '—'}</td>
					<td class="nowrap">
						<div class="so">{p.container || '柜号未知'}</div>
						<div class="text-muted small">{p.loading_order}</div>
					</td>
					<td class="nowrap" class:red={p.eta_passed}>{md(p.eta)}</td>
					<td class="nowrap">{md(p.arrived_on)}</td>
					<td class="num">{p.orders || ''}{#if p.overdue}<div class="red small">逾期 {p.overdue}</div>{/if}</td>
					<td class="small" style="min-width:190px">
						{#if p.kind === 'pick'}
							{#each p.customers as c}<div>{c.name}（{c.orders} / {md(c.earliest_ship)}）</div>{/each}
						{:else if p.kind === 'waiting_others'}
							依赖它的订单还在等其他柜：{p.waiting_orders.join('、')}
						{:else}
							没有 C 类订单依赖，可最后提
							{#if p.contents_text}<div class="text-muted">柜里：{p.contents_text}</div>{/if}
						{/if}
					</td>
					<td class="num">{p.kind === 'pick' ? p.new_ready_count : ''}</td>
					<td class="num">{p.kind === 'pick' ? p.cumulative : ''}</td>
					<td class="small" style="min-width:300px">
						{#each p.order_lines.slice(0, open === p.key ? undefined : 3) as line}
							<div class:red={line.includes('⚠')}>{line}</div>
						{/each}
						{#if open !== p.key && p.order_lines.length > 3}<div class="text-muted">… 共 {p.order_lines.length} 单</div>{/if}
						{#if p.past_cancel.length}<div class="red">已过取消日：{p.past_cancel.join('、')}，先和客户确认</div>{/if}
					</td>
				</tr>
				{#if open === p.key}
					<tr class="expand">
						<td colspan="9">
							{#if p.contents.length}
								<table class="table small">
									<thead><tr><th>Item</th><th>品名</th><th class="num">柜内数量</th><th class="num">已锁</th><th class="num">未锁</th><th class="num">锁给本次 C 单</th></tr></thead>
									<tbody>
										{#each p.contents as c}
											<tr><td>{c.item}</td><td>{c.name}</td><td class="num">{n(c.quantity)}</td><td class="num">{n(c.locked)}</td><td class="num">{n(c.unlocked)}</td><td class="num">{n(c.to_c_orders)}</td></tr>
										{/each}
									</tbody>
								</table>
							{:else}
								<span class="text-muted small">这次数据里没有这个柜的 SKU 明细。</span>
							{/if}
						</td>
					</tr>
				{/if}
			{/each}
		</tbody>
	</table>
</div>
