<script lang="ts">
	import { tr, md, n, stamp } from '$lib/transit/state.svelte';
	import { i18n, t } from '$lib/i18n.svelte';
	import type { Move } from '$lib/api/transit';

	let r = $derived(tr.result!);
	let open = $state<string | null>(null);

	const SIDE: Record<string, { label: string; tag: string }> = {
		from: { get label() { return t('原仓订单', 'Old warehouse'); }, tag: 'tag-red' },
		to: { get label() { return t('新仓订单', 'New warehouse'); }, tag: 'tag-green' },
		other: { get label() { return t('其他仓', 'Other warehouse'); }, tag: 'tag-neutral' }
	};

	function shown(m: Move): boolean {
		const w = tr.warehouse;
		return !w || [m.from_warehouse, m.to_warehouse, m.warehouse_now].includes(w);
	}

	const HIDE_UNKNOWN = 'pfa.transit.moves.hideUnknown';
	function readHide(): boolean {
		try {
			return localStorage.getItem(HIDE_UNKNOWN) === '1';
		} catch {
			return false;
		}
	}
	let hideUnknown = $state(readHide());
	function toggleUnknown() {
		try {
			localStorage.setItem(HIDE_UNKNOWN, hideUnknown ? '1' : '0');
		} catch {
			// private window etc. — the choice just isn't remembered
		}
	}

	let inWarehouse = $derived(r.moves.filter(shown));
	let unknown = $derived(inWarehouse.filter((m) => !m.from_warehouse).length);
	let moves = $derived(hideUnknown ? inWarehouse.filter((m) => m.from_warehouse) : inWarehouse);
	const id = (m: Move) => `${m.container_id}|${m.at}`;
	const count = (m: Move, side: string) => new Set(m.orders.filter((o) => o.side === side).map((o) => o.order_number)).size;
	/** "United Scents 12 · MY SALES 3": orders per company on one side */
	function corps(m: Move, side: string): string {
		const by = new Map<string, Set<string>>();
		for (const o of m.orders.filter((o) => o.side === side)) {
			const k = (o.corp || t('未知', 'unknown')).replace(/ (LLC|INC|Inc\.?)$/i, '');
			by.set(k, (by.get(k) ?? new Set()).add(o.order_number));
		}
		return [...by].map(([k, v]) => `${k} ${v.size}`).join(' · ');
	}
</script>

<svelte:head>
	<title>{t('调仓 — 海运在途', 'Moves — Ocean transit')}</title>
</svelte:head>

<p class="text-muted small" style="margin:0 0 var(--space-2)">
	{#if i18n.lang === 'zh'}
		来自门户运输单的修改记录（Trace 里的"运输目标仓库变更"）。门户只记改了，不记从哪个仓改到哪个仓：
		原仓 / 新仓按改仓前后两次拉取时看到的仓推出来，改仓发生在第一次拉取之前的原仓未知。
		订单包括现在锁在这个柜上的，以及改仓前锁在这个柜上、之后被改锁到别的柜或释放了的（"现在"一列写明），原仓的排前面。点一行看订单和 SKU。
	{:else}
		From the change logs of the portal's transport orders ("target warehouse change" in Trace). The portal logs only that it changed, not from where to where:
		old / new warehouse are inferred from the pulls just before and after the move; for a move before the first pull, the old warehouse is unknown.
		Orders include those locked on this container now, and those locked on it before the move and since relocked elsewhere or released (the "Now" column says which), old-warehouse ones first. Click a row for its orders and SKUs.
	{/if}
</p>

<div class="toolbar">
	<label class="field">
		<input type="checkbox" bind:checked={hideUnknown} onchange={toggleUnknown} />
		{t('隐藏原仓未知的柜', 'Hide containers with an unknown old warehouse')}
	</label>
	<span class="text-muted small">
		{t(`${moves.length} 个柜`, `${moves.length} containers`)}{#if unknown}{t(`（原仓未知 ${unknown} 个`, ` (${unknown} with unknown old warehouse`)}{hideUnknown ? t('，已隐藏', ', hidden') : ''}{t('）', ')')}{/if}
	</span>
</div>

{#if moves.length}
	<div class="table-card table-wrap">
		<table class="table" style="min-width:1000px">
			<thead>
				<tr>
					<th>{t('改仓时间', 'Moved at')}</th><th>{t('柜号 / 装柜单', 'Container / loading order')}</th><th>{t('原仓 → 新仓', 'Old → new warehouse')}</th><th>{t('当前', 'Now')}</th><th>ETA</th>
					<th class="num">SKU</th><th class="num">{t('件', 'Pcs')}</th><th class="num">{t('原仓订单', 'Old-warehouse orders')}</th><th class="num">{t('新仓订单', 'New-warehouse orders')}</th>
				</tr>
			</thead>
			<tbody>
				{#each moves as m (id(m))}
					<tr style="cursor:pointer;vertical-align:top" onclick={() => (open = open === id(m) ? null : id(m))}>
						<td class="nowrap">
							{stamp(m.at)}<div class="text-muted small">{m.operator || '—'}</div>
							{#if m.earlier.length}<div class="text-muted small">{t(`之前还改过 ${m.earlier.length} 次`, `moved ${m.earlier.length} more times before`)}</div>{/if}
						</td>
						<td class="nowrap">
							<div class="so">{m.container || t('无柜号', 'No container no.')}</div>
							<div class="text-muted small">{m.loading_order} · {m.shipment}</div>
						</td>
						<td class="nowrap">
							<span class:text-muted={!m.from_warehouse}>{m.from_warehouse || t('原仓未知', 'Old warehouse unknown')}</span>
							→ <strong>{m.to_warehouse || t('中间又改过', 'changed again since')}</strong>
							{#if m.to_warehouse && m.warehouse_now !== m.to_warehouse}<div class="text-muted small">{t('现在：', 'Now: ')}{m.warehouse_now}</div>{/if}
						</td>
						<td class="nowrap">{m.status_name}{#if m.arrived}<div class="text-muted small">{t('收货', 'Received')} {md(m.arrived)}</div>{/if}</td>
						<td class="nowrap">{md(m.eta)}</td>
						<td class="num">{m.lines.length}</td>
						<td class="num">{n(m.lines.reduce((a, l) => a + l.pieces, 0))}</td>
						<td class="num" class:red={count(m, 'from') > 0}>
							{count(m, 'from') || ''}
							{#if count(m, 'from')}<div class="text-muted small">{corps(m, 'from')}</div>{/if}
						</td>
						<td class="num">{count(m, 'to') || ''}</td>
					</tr>
					{#if open === id(m)}
						<tr class="expand">
							<td colspan="9">
								<div class="small text-muted" style="margin-bottom:var(--space-2)">
									{t('门户记录：', 'Portal log: ')}{m.description}
									{#each m.earlier as e}
										<div>{t('更早：', 'Earlier: ')}{stamp(e.at)} {e.operator || '—'}{t('，', ', ')}{e.from_warehouse || t('未知', 'unknown')} → {e.to_warehouse || t('未知', 'unknown')}</div>
									{/each}
								</div>
								{#if m.orders.length}
									<div class="small" style="margin-bottom:4px"><strong>{t('锁在这个柜上的订单', 'Orders locked on this container')}</strong></div>
									<table class="table small" style="margin-bottom:var(--space-3)">
										<thead><tr><th></th><th>{t('订单所在仓', 'Order warehouse')}</th><th>{t('订单', 'Order')}</th><th>{t('公司', 'Company')}</th><th>{t('客户', 'Customer')}</th><th>SKU</th><th class="num">{t('件', 'Pcs')}</th><th>Ship</th><th>Cancel</th><th>{t('现在', 'Now')}</th></tr></thead>
										<tbody>
											{#each m.orders as o}
												<tr>
													<td><span class="tag {SIDE[o.side].tag}">{SIDE[o.side].label}</span></td>
													<td>{o.warehouse || '—'}</td>
													<td>{o.order_number}</td>
													<td class="nowrap">{o.corp || '—'}{#if o.external_corp}<div class="text-muted small">{t('外部：', 'External: ')}{o.external_corp}</div>{/if}</td>
													<td>{o.customer}</td>
													<td>{o.item}</td>
													<td class="num">{n(o.quantity)}</td>
													<td>{md(o.ship_date)}</td>
													<td>{md(o.cancel_date)}</td>
													<td class:red={!o.still_locked && (!o.now || o.now.locked < o.now.ordered)}>
														{#if o.still_locked}
															{t('仍锁在本柜', 'Still locked here')}
														{:else}
															{#if o.relocked_to}
																<div>{t(`改锁 ${n(o.relocked_quantity)} 件到 ${o.relocked_to}`, `Relocked ${n(o.relocked_quantity)} pcs to ${o.relocked_to}`)}{o.relocked_eta ? ` (ETA ${md(o.relocked_eta)})` : ''}</div>
															{/if}
															{#if o.now}
																<div class="small">
																	{t(`订单 ${o.now.status}：订 ${n(o.now.ordered)}，已锁 ${n(o.now.locked)}`, `Order ${o.now.status}: ordered ${n(o.now.ordered)}, locked ${n(o.now.locked)}`)}
																	{t(`（现货 ${n(o.now.locked - o.now.locked_transit)} / 在途 ${n(o.now.locked_transit)}）`, ` (stock ${n(o.now.locked - o.now.locked_transit)} / in transit ${n(o.now.locked_transit)})`)}{#if o.now.locked < o.now.ordered}{t(`，还缺 ${n(o.now.ordered - o.now.locked)}`, `, ${n(o.now.ordered - o.now.locked)} short`)}{/if}
																</div>
															{:else}
																<div class="small">{t('原仓查不到这个 SKU 的锁（订单可能已发货或取消）', 'No lock for this SKU at the old warehouse (the order may have shipped or been canceled)')}</div>
															{/if}
														{/if}
													</td>
												</tr>
											{/each}
										</tbody>
									</table>
								{:else}
									<p class="text-muted small">{t('没查到锁在这个柜上的订单', 'No orders found locked on this container')}{m.status_name === 'Arrived' ? t('（柜已收货，在途锁已转成现货锁）', ' (received, so its in-transit locks became stock locks)') : ''}{t('。', '.')}</p>
								{/if}
								{#if m.lines.length}
									<div class="small" style="margin-bottom:4px">
										<strong>{t('柜内 SKU', 'SKUs in the container')}</strong>{t('：', ': ')}{m.from_warehouse ? t(`${m.from_warehouse} 少了、`, `${m.from_warehouse} loses and `) : ''}{t(`${m.to_warehouse || m.warehouse_now} 多了这批在途`, `${m.to_warehouse || m.warehouse_now} gains this stock in transit`)}
									</div>
									<table class="table small">
										<thead><tr><th>SKU</th><th>{t('品名', 'Name')}</th><th class="num">{t('件', 'Pcs')}</th><th class="num">{t('现在已锁', 'Locked now')}</th><th class="num">{t('改仓前已锁', 'Locked before the move')}</th></tr></thead>
										<tbody>
											{#each m.lines as l}
												<tr>
													<td class="nowrap">{l.item || '—'}</td>
													<td>{l.name}</td>
													<td class="num">{n(l.pieces)}</td>
													<td class="num">{l.locked ? n(l.locked) : ''}</td>
													<td class="num" class:red={l.locked_before !== null && l.locked_before > l.locked}>{l.locked_before === null ? '—' : l.locked_before ? n(l.locked_before) : ''}</td>
												</tr>
											{/each}
										</tbody>
									</table>
								{/if}
							</td>
						</tr>
					{/if}
				{/each}
			</tbody>
		</table>
	</div>
{:else}
	<div class="card" style="text-align:center;padding:var(--space-6)">
		<p style="margin:0">{hideUnknown && unknown ? t('隐藏原仓未知的之后，没有别的改仓。', 'With unknown old warehouses hidden, there are no other moves.') : t('最近没有改目标仓的柜。', 'No container changed destination warehouse recently.')}</p>
		<p class="text-muted small" style="margin:var(--space-2) 0 0">{t('改仓记录在每次拉取时更新；天数在设置的"调仓"里改。', 'Moves update with every pull; the number of days is under "Moves" in Settings.')}</p>
	</div>
{/if}
