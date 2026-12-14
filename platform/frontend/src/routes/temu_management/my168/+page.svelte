<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type ProductsCheck, type ListingEntry } from '$lib/api/temu_shipping';
	import { run, onJobEnd, busy, loadMeta } from '$lib/temu_management/shipping.svelte';
	import { tm, stamp } from '$lib/temu_management/state.svelte';
	import ShipJob from '$lib/temu_management/ShipJob.svelte';
	import { t } from '$lib/i18n.svelte';

	let check = $state<ProductsCheck>({});
	let picked = $state<Set<string>>(new Set());
	let error = $state('');
	let message = $state('');
	let show = $state<ListingEntry['status'] | 'all'>('missing');

	async function load() {
		check = await api.products();
		picked = new Set((check.rows ?? []).filter((r) => r.status === 'missing').map((r) => r.sku_id));
	}

	onMount(() => {
		loadMeta();
		load().catch((e) => (error = String(e)));
		return onJobEnd(() => load().catch(() => {}));
	});

	let counts = $derived(
		(check.rows ?? []).reduce(
			(acc, r) => ({ ...acc, [r.status]: (acc[r.status] ?? 0) + 1 }),
			{} as Record<string, number>
		)
	);
	let rows = $derived((check.rows ?? []).filter((r) => show === 'all' || r.status === show));
	let failed = $derived((check.results ?? []).filter((r) => !r.ok));

	function toggle(sku: string, on: boolean) {
		const next = new Set(picked);
		if (on) next.add(sku);
		else next.delete(sku);
		picked = next;
	}

	const STATUS: Record<ListingEntry['status'], [string, () => string]> = {
		missing: ['tag-amber', () => t('待创建', 'To create')],
		exists: ['tag-green', () => t('已存在', 'Exists')],
		different: ['tag-accent', () => t('不一致', 'Differs')],
		problem: ['tag-neutral', () => t('无法解析', "Can't read")]
	};
</script>

<svelte:head>
	<title>{t('my168 商品 — Temu', 'my168 products — Temu')}</title>
</svelte:head>

<ShipJob />
{#if error}<div class="banner error">{error}</div>{/if}
{#if message}<div class="banner ok">{message}</div>{/if}

<div class="card" style="margin-bottom:var(--space-3)">
	<p class="small" style="margin:0 0 var(--space-2)">
		{t('「Listing 管理」里有 Temu SKU ID 的 listing，和 my168「My Products」对比：my168 还没有的可以勾选后一键创建（商品编号 = Temu SKU ID，子商品 = 每个货号的零售 SKU「货号-A」× 件数）。', 'Listings with a Temu SKU ID compared with my168 "My Products": tick the ones my168 doesn\'t have yet and create them (number = the Temu SKU ID, subs = each item\'s retail SKU "<item>-A" × units).')}
		<br /><span class="text-muted">{t('Listing 来自 Google 表，最近读取于', 'Listings come from the Google Sheet, last read')} {stamp(tm.result?.sync?.at)}{t('；表改过的话先点上方「只同步表格」。', '; if the sheet changed, use "Sync sheet only" above first.')}</span>
	</p>
	<div style="display:flex;gap:var(--space-2);flex-wrap:wrap;align-items:center">
		<button class="btn" disabled={busy()} onclick={() => run(() => api.checkProducts())}>{t('和 my168 对比', 'Compare with my168')}</button>
		{#if check.checked_at}<span class="text-muted small">{t('上次对比', 'Last compared')} {check.checked_at.replace('T', ' ')}</span>{/if}
	</div>
</div>

{#if failed.length}
	<div class="banner error">
		{t('这些没创建成功：', 'These were not created: ')}
		{#each failed as f}<div>{f.sku_id}: {f.message}</div>{/each}
	</div>
{/if}

{#if check.rows}
	<div class="toolbar">
		<span class="seg" role="radiogroup" aria-label={t('筛选', 'Filter')}>
			{#each ['missing', 'different', 'problem', 'exists', 'all'] as k}
				<label class="seg-opt">
					<input type="radio" name="show" checked={show === k} onchange={() => (show = k as typeof show)} />
					{k === 'all' ? t('全部', 'All') : STATUS[k as ListingEntry['status']][1]()} {k === 'all' ? check.rows.length : (counts[k] ?? 0)}
				</label>
			{/each}
		</span>
		<button class="btn" style="margin-left:auto" disabled={busy() || !picked.size}
			onclick={() => confirm(t(`在 my168 创建 ${picked.size} 个商品？`, `Create ${picked.size} products in my168?`)) && run(() => api.createProducts([...picked]))}>
			{t(`在 my168 创建选中的 ${picked.size} 个`, `Create the ${picked.size} selected in my168`)}
		</button>
	</div>

	<div class="table-card table-wrap">
		<table class="table">
			<thead>
				<tr>
					<th></th>
					<th>#</th>
					<th>Temu SKU ID</th>
					<th>Listing</th>
					<th>{t('Sheet：货号 × 数量', 'Sheet: item × qty')}</th>
					<th>my168</th>
					<th>{t('状态', 'Status')}</th>
				</tr>
			</thead>
			<tbody>
				{#each rows as r (r.sku_id + r.row)}
					{@const [tag, label] = STATUS[r.status]}
					<tr>
						<td>{#if r.status === 'missing'}<input type="checkbox" checked={picked.has(r.sku_id)} onchange={(e) => toggle(r.sku_id, (e.currentTarget as HTMLInputElement).checked)} />{/if}</td>
						<td class="text-muted">{r.row}</td>
						<td class="nowrap">{r.sku_id}</td>
						<td class="small">{r.title}<div class="text-muted">{r.type} · Pack {r.pack}</div></td>
						<td class="small">
							{#each r.components as c}<div>{c.retail} × {c.quantity}</div>{/each}
							{#if r.problem}<div style="color:var(--color-danger, #c0392b)">{r.problem}<br /><span class="text-muted">ITEM NO.: {r.item_no}</span></div>{/if}
						</td>
						<td class="small">
							{#if r.my168}
								<div>{r.my168.name}</div>
								{#each r.my168.subs as s}<div class="text-muted">{s.retail} × {s.quantity}</div>{/each}
							{:else}—{/if}
						</td>
						<td><span class="tag {tag}">{label()}</span></td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	<p class="text-muted small">{t('「不一致」只提示，不会自动改 my168；请在 my168 里核对后手动修改。', '"Differs" is only flagged; my168 is never changed automatically. Check and fix it in my168 by hand.')}</p>
{/if}
