<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Batch, type BatchInfo, type Order } from '$lib/api/temu_shipping';
	import { ship, run, onJobEnd, busy, fmt, loadMeta } from '$lib/temu_management/shipping.svelte';
	import ShipJob from '$lib/temu_management/ShipJob.svelte';
	import { t } from '$lib/i18n.svelte';

	let batches = $state<BatchInfo[]>([]);
	let batchId = $state<string | null>(null);
	let batch = $state<Batch | null>(null);
	let error = $state('');
	let message = $state('');
	let uploading = $state(false);
	let labelPdf = $state<File | null>(null);
	let labelReport = $state<File | null>(null);
	let editing = $state<string | null>(null);
	let draft = $state({ length_in: 0, width_in: 0, height_in: 0, lb: 0, oz: 0 });
	let filter = $state<'all' | 'problems' | 'ready' | 'done'>('all');

	async function loadBatches(select?: string) {
		batches = await api.batches();
		batchId = select ?? batchId ?? batches[0]?.id ?? null;
		if (batchId) batch = await api.batch(batchId);
		else batch = null;
	}

	onMount(() => {
		loadMeta();
		loadBatches().catch((e) => (error = String(e)));
		return onJobEnd(() => loadBatches().catch(() => {}));
	});

	async function act(fn: () => Promise<Batch | void>, done = '') {
		error = message = '';
		try {
			const b = await fn();
			if (b) batch = b;
			if (done) message = done;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	async function newBatch(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		if (!file) return;
		uploading = true;
		await act(async () => {
			const b = await api.newBatch(file);
			await loadBatches(b.id);
			return b;
		}, t('已读入订单表。下一步：读取 my168 商品并分仓。', 'Order export loaded. Next: read my168 products and choose warehouses.'));
		uploading = false;
		input.value = '';
	}

	async function choose(id: string) {
		batchId = id;
		await act(() => api.batch(id));
	}

	function pickFile(e: Event): File | null {
		return (e.currentTarget as HTMLInputElement).files?.[0] ?? null;
	}

	const id = () => batch!.id;

	let dragging = $state(false);

	/** Files dropped on the labels card: a PDF is the labels, a sheet the new export. */
	function dropLabels(e: DragEvent) {
		e.preventDefault();
		dragging = false;
		for (const f of Array.from(e.dataTransfer?.files ?? [])) {
			if (/\.pdf$/i.test(f.name)) labelPdf = f;
			else if (/\.(xlsx|csv)$/i.test(f.name)) labelReport = f;
		}
	}

	async function uploadLabels() {
		await act(() => api.labels(id(), labelPdf, labelReport), t('已匹配面单。', 'Labels matched.'));
		if (!error) labelPdf = labelReport = null;
	}

	/** 45.4 oz → { lb: 2, oz: 13.4 }: whole pounds and the ounces left over, as the label form takes them. */
	function lbOz(weightOz: number): { lb: number; oz: number } {
		const lb = Math.floor((weightOz + 1e-9) / 16);
		return { lb, oz: Math.round((weightOz - lb * 16) * 100) / 100 };
	}

	function weightText(weightOz: number): string {
		const { lb, oz } = lbOz(weightOz);
		return `${lb} lb ${oz} oz`;
	}

	function startEdit(o: Order) {
		editing = o.order_id;
		draft = {
			length_in: o.package.length_in,
			width_in: o.package.width_in,
			height_in: o.package.height_in,
			...lbOz(o.package.weight_oz)
		};
	}

	async function saveEdit(o: Order) {
		const { lb, oz, ...size } = draft;
		await act(() => api.patchOrder(id(), o.order_id, { package: { ...size, weight_oz: (lb || 0) * 16 + (oz || 0) } }));
		editing = null;
	}

	let shown = $derived(
		(batch?.orders ?? []).filter((o) => {
			if (filter === 'problems') return !o.skip && !o.imported && (!!o.error || !!o.package.problem || !o.warehouse);
			if (filter === 'ready') return !o.skip && !o.blocked && !o.confirmed;
			if (filter === 'done') return o.confirmed;
			return true;
		})
	);

	let canSubmit = $derived(!!batch && batch.counts.ready > batch.counts.labeled);
	let canConfirm = $derived(!!batch && batch.orders.some((o) => o.imported && o.labeled && !o.confirmed && !o.skip));

	function statusTag(o: Order): [string, string] {
		if (o.skip) return ['tag-neutral', t('已排除', 'Left out')];
		if (o.confirmed) return ['tag-green', o.my168_status || t('已推仓', 'Sent')];
		if (o.labeled) return ['tag-accent', t('已导入+面单', 'Imported + label')];
		if (o.imported) return ['tag-amber', t('已导入，缺面单', 'Imported, no label')];
		if (!o.blocked) return ['tag-accent', t('可提交', 'Ready')];
		return ['tag-amber', o.blocked];
	}
</script>

<svelte:head>
	<title>{t('发货 → my168 — Temu', 'Shipping → my168 — Temu')}</title>
</svelte:head>

<p class="text-muted small" style="margin-top:0">
	{t(
		'TEMU 订单表 → 按 listing 真实尺寸算面单尺寸重量（每边 +3 cm、重量分档加 buffer）、按库存分仓 → 在 TEMU 买面单 → 导入 my168、上传面单、推给仓库。',
		"TEMU order export → label size and weight from the listings' real sizes (plus 3 cm a side and a tiered weight buffer), warehouse from stock → buy labels on TEMU → import into my168, upload labels, send to the warehouse."
	)}
</p>

<ShipJob />

{#if error}<div class="banner error">{error}</div>{/if}
{#if message}<div class="banner ok">{message}</div>{/if}

<div class="toolbar">
	<label class="btn">
		{uploading ? t('读取中…', 'Reading…') : t('上传 TEMU 订单表', 'Upload TEMU order export')}
		<input type="file" accept=".xlsx,.csv" style="display:none" onchange={newBatch} disabled={uploading} />
	</label>
	{#if batches.length}
		<label class="field">
			{t('批次', 'Batch')}
			<select class="input" value={batchId} onchange={(e) => choose((e.currentTarget as HTMLSelectElement).value)}>
				{#each batches as b}
					<option value={b.id}>{b.id} · {b.report_name} · {t(`${b.orders} 单`, `${b.orders} orders`)}{b.confirmed ? ` · ${t('已推', 'sent')} ${b.confirmed}` : ''}</option>
				{/each}
			</select>
		</label>
	{/if}
	<span class="text-muted small" style="margin-left:auto">
		{t('TEMU 卖家中心 → 订单 → 导出（待发货订单）', 'TEMU Seller Center → Orders → Export (orders to ship)')}
	</span>
</div>

{#if !batch}
	<div class="card" style="text-align:center;padding:var(--space-8)">
		<p style="margin:0">{t('先上传从 TEMU 导出的订单表（xlsx 或 csv）。', 'Start by uploading the order export from TEMU (xlsx or csv).')}</p>
	</div>
{:else}
	{@const c = batch.counts}
	<div class="steps">
		<div class="card step">
			<div class="card-kicker">1 · {t('面单尺寸、my168 商品、分仓', 'Label sizes, my168 products, warehouses')}</div>
			<p class="small">
				{t(`${c.orders} 单；缺面单尺寸 ${c.no_package}，未分仓 ${c.no_warehouse}。`, `${c.orders} orders; ${c.no_package} without label size, ${c.no_warehouse} without warehouse.`)}
				{#if batch.stock_at}<br /><span class="text-muted">{t('库存读取于', 'Stock read')} {batch.stock_at.replace('T', ' ')}</span>{/if}
			</p>
			{#if batch.missing_skus.length}
				<p class="small" style="color:var(--color-danger, #c0392b)">
					{t('my168 还没有这些 SKU：', 'my168 has no product for: ')}{batch.missing_skus.join(', ')} —
					<a href="/temu_management/my168">{t('去「my168 商品」创建', 'create them on my168 products')}</a>
				</p>
			{/if}
			<div class="row-btns">
				<button class="btn" disabled={busy()} onclick={() => run(() => api.prepare(id(), true))}>{t('读取 my168 商品 + 库存并分仓', 'Read my168 products + stock, choose warehouses')}</button>
				<button class="btn btn-ghost" disabled={busy()} onclick={() => run(() => api.prepare(id(), false))}>{t('只读商品（不读库存）', 'Products only (no stock)')}</button>
				<button class="btn btn-ghost" onclick={() => act(() => api.refresh(id()), t('已按最新的 listing 尺寸和设置重算。', 'Recomputed from the latest listing sizes and settings.'))}>{t('重算', 'Recompute')}</button>
			</div>
			<p class="text-muted small">{t('面单尺寸来自「Listing 管理」里每套的真实尺寸和重量，缺的去那里填，填完点「重算」。库存来自 my168：每个仓的电商可用 + 批发可用。', 'Label sizes come from each listing\'s real per-set size and weight on Listings; fill in what\'s missing there, then Recompute. Stock is my168\'s: each warehouse\'s retail plus wholesale available.')}</p>
		</div>

		<div class="card step">
			<div class="card-kicker">2 · {t('在 TEMU 买面单', 'Buy labels on TEMU')}</div>
			<p class="small">{t('按清单里每单的仓库（发货地址）和尺寸重量买面单，买完下载 merged 面单 PDF，再导出一次订单表（带 tracking number）。', "Buy each order's label with its warehouse (ship-from) and size/weight from the list, then download the merged label PDF and export the orders again (now with tracking numbers).")}</p>
			<a class="btn" href={api.purchaseListUrl(batch.id)}>{t('下载面单购买清单', 'Download label purchase list')}</a>
		</div>

		<div class="card step" class:drop={dragging} role="region" aria-label={t('上传面单', 'Upload labels')}
			ondragover={(e) => { e.preventDefault(); dragging = true; }}
			ondragleave={() => (dragging = false)}
			ondrop={dropLabels}>
			<div class="card-kicker">3 · {t('上传面单', 'Upload labels')}</div>
			<p class="small">
				{t(`有 tracking ${c.tracking} / ${c.orders}，面单已匹配 ${c.labels}。`, `${c.tracking} / ${c.orders} with tracking, ${c.labels} labels matched.`)}
				{#if batch.unmatched_pages.length}<br /><span style="color:var(--color-danger, #c0392b)">{t('PDF 里有页没对上订单：第 ', 'PDF pages matching no order: ')}{batch.unmatched_pages.map((p) => p + 1).join(', ')}{t(' 页', '')}</span>{/if}
			</p>
			<div class="pick">
				<label class="btn">
					{t('选择面单 PDF', 'Choose label PDF')}
					<input type="file" accept=".pdf" style="display:none" onchange={(e) => (labelPdf = pickFile(e))} />
				</label>
				<span class="small {labelPdf ? '' : 'text-muted'}">{labelPdf?.name ?? t('未选', 'none')}</span>
			</div>
			<div class="pick">
				<label class="btn">
					{t('选择买完面单后的订单表', 'Choose the order export after buying')}
					<input type="file" accept=".xlsx,.csv" style="display:none" onchange={(e) => (labelReport = pickFile(e))} />
				</label>
				<span class="small {labelReport ? '' : 'text-muted'}">{labelReport?.name ?? t('未选', 'none')}</span>
			</div>
			<button class="btn" disabled={!labelPdf && !labelReport} onclick={uploadLabels}>{t('上传并匹配', 'Upload and match')}</button>
			<p class="text-muted small">{t('也可以把 PDF 和订单表直接拖到这张卡片上。', 'Or drag the PDF and the order export onto this card.')}</p>
		</div>

		<div class="card step">
			<div class="card-kicker">4 · my168</div>
			<p class="small">
				{t(`可提交 ${c.ready}；已导入 ${c.imported}，已挂面单 ${c.labeled}，已推仓 ${c.confirmed}。`, `${c.ready} ready; ${c.imported} imported, ${c.labeled} with label, ${c.confirmed} sent.`)}
				{#if c.errors}<br /><span style="color:var(--color-danger, #c0392b)">{t(`${c.errors} 单有错误，见下表`, `${c.errors} orders with errors, see below`)}</span>{/if}
			</p>
			<div class="row-btns">
				<button class="btn" disabled={busy() || !canSubmit} onclick={() => run(() => api.submit(id()))}>{t('导入订单 + 上传面单', 'Import orders + upload labels')}</button>
				<button class="btn" disabled={busy() || !canConfirm} onclick={() => confirm(t('把已导入且有面单的订单推给仓库？', 'Send the imported orders with labels to the warehouse?')) && run(() => api.confirm(id()))}>{t('推给仓库', 'Send to warehouse')}</button>
			</div>
			<p class="text-muted small">
				{t('也可以手动：', 'Or by hand: ')}<a href={api.my168ImportUrl(batch.id)}>{t('导入 Excel', 'import Excel')}</a> · <a href={api.labelsPdfUrl(batch.id)}>{t('面单 PDF', 'label PDF')}</a>
			</p>
		</div>
	</div>

	<div class="toolbar" style="margin-top:var(--space-4)">
		<span class="seg" role="radiogroup" aria-label={t('筛选', 'Filter')}>
			{#each [['all', t('全部', 'All')], ['problems', t('有问题', 'Problems')], ['ready', t('待提交', 'To submit')], ['done', t('已推仓', 'Sent')]] as [k, label]}
				<label class="seg-opt"><input type="radio" name="f" checked={filter === k} onchange={() => (filter = k as typeof filter)} />{label}</label>
			{/each}
		</span>
		<span class="text-muted small">{shown.length} / {batch.orders.length}</span>
	</div>

	<div class="table-card table-wrap">
		<table class="table">
			<thead>
				<tr>
					<th></th>
					<th>Order ID</th>
					<th>SKU × {t('数量', 'qty')}</th>
					<th>{t('州', 'State')}</th>
					<th>{t('仓库', 'Warehouse')}</th>
					<th>{t('面单尺寸 (in) / 重量', 'Label size (in) / weight')}</th>
					<th>Tracking</th>
					<th>{t('状态', 'Status')}</th>
				</tr>
			</thead>
			<tbody>
				{#each shown as o (o.order_id)}
					{@const [tag, label] = statusTag(o)}
					<tr class:muted-row={o.skip}>
						<td>
							<input type="checkbox" title={t('勾掉 = 这一批不处理', 'Untick = leave out of this batch')} checked={!o.skip} disabled={o.imported}
								onchange={(e) => act(() => api.patchOrder(id(), o.order_id, { skip: !(e.currentTarget as HTMLInputElement).checked }))} />
						</td>
						<td class="nowrap">{o.order_id}<div class="text-muted small">{o.purchase_date.slice(0, 16)}</div></td>
						<td class="small">
							{#each o.lines as l}
								<div>{l.sku_id} × {l.quantity}
									{#each batch.sku_map[l.sku_id] ?? [] as m}<span class="text-muted"> · {m.item}×{m.quantity * l.quantity}</span>{/each}
								</div>
							{/each}
						</td>
						<td>{o.state}</td>
						<td class="small">
							<select class="input" style="min-width:110px" value={o.warehouse} disabled={o.imported}
								onchange={(e) => act(() => api.patchOrder(id(), o.order_id, { warehouse: (e.currentTarget as HTMLSelectElement).value }))}>
								<option value="">—</option>
								{#each ship.meta?.warehouses ?? [] as w}<option value={w}>{w}</option>{/each}
							</select>
							<div class="text-muted">{o.warehouse_note}</div>
							{#each batch.stock_at ? Object.entries(o.stock) : [] as [sku, per]}
								<div class="text-muted">{sku}: {Object.entries(per).map(([w, q]) => `${w} ${q}`).join(' · ') || t('无库存数据', 'no stock data')}</div>
							{/each}
						</td>
						<td class="small">
							{#if editing === o.order_id}
								<div class="edit">
									<input class="input" type="number" step="0.1" bind:value={draft.length_in} />×
									<input class="input" type="number" step="0.1" bind:value={draft.width_in} />×
									<input class="input" type="number" step="0.1" bind:value={draft.height_in} />
									<input class="input" type="number" step="1" min="0" bind:value={draft.lb} />lb
									<input class="input" type="number" step="1" min="0" max="15.99" bind:value={draft.oz} />oz
								</div>
								<button class="btn btn-ghost" onclick={() => saveEdit(o)}>{t('保存', 'Save')}</button>
								<button class="btn btn-ghost" onclick={() => (editing = null)}>{t('取消', 'Cancel')}</button>
							{:else if o.package.weight_oz}
								<span class="num">{fmt(o.package.length_in)} × {fmt(o.package.width_in)} × {fmt(o.package.height_in)} · {weightText(o.package.weight_oz)}</span>
								{#if o.package.source === 'manual'}<span class="tag tag-accent">{t('手填', 'Manual')}</span>{/if}
								<div class="text-muted">{o.package.detail}</div>
								{#if !o.imported}
									<button class="link" onclick={() => startEdit(o)}>{t('修改', 'Edit')}</button>
									{#if o.package.source === 'manual'}<button class="link" onclick={() => act(() => api.patchOrder(id(), o.order_id, { package: null }))}>{t('恢复自动', 'Back to auto')}</button>{/if}
								{/if}
							{:else if o.imported}
								<span class="text-muted" title={t('已在 my168，不用再买面单', 'Already in my168; no label to buy')}>—</span>
							{:else}
								<span style="color:var(--color-danger, #c0392b)">{o.package.problem || t('未计算', 'Not computed')}</span>
								{#if /Listing|listing/.test(o.package.problem)}<a class="link" href="/temu_management/listings">{t('打开 Listing 管理', 'Open Listings')}</a>{/if}
								<button class="link" onclick={() => startEdit(o)}>{t('手填', 'Type in')}</button>
							{/if}
						</td>
						<td class="small nowrap">
							{o.tracking || '—'}
							{#if o.label_pages.length}<div class="text-muted">{t('面单第', 'Label p.')} {o.label_pages.map((p) => p + 1).join(',')}{t(' 页', '')}</div>{/if}
						</td>
						<td class="small">
							<span class="tag {tag}">{label}</span>
							{#if o.error}<div style="color:var(--color-danger, #c0392b)">{o.error}</div>{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{/if}

<style>
	.steps {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
		gap: var(--space-3);
		margin-top: var(--space-3);
	}
	.step p {
		margin: var(--space-2) 0;
	}
	.pick {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		flex-wrap: wrap;
		margin-bottom: var(--space-2);
	}
	.step.drop {
		outline: 2px dashed var(--color-accent, #b07d3b);
		outline-offset: -6px;
	}
	.row-btns {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}
	.edit {
		display: flex;
		align-items: center;
		gap: 2px;
		margin-bottom: 4px;
	}
	.edit .input {
		width: 58px;
		padding: 2px 4px;
	}
	.link {
		background: none;
		border: none;
		padding: 0 6px 0 0;
		color: var(--color-accent);
		cursor: pointer;
		font-size: 12px;
	}
</style>
