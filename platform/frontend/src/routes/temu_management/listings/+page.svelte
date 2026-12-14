<script lang="ts">
	import { tm, n, q, applySaved, stamp, load, loadMeta } from '$lib/temu_management/state.svelte';
	import { api, type Edit, type Listing, type ListingChanges } from '$lib/api/temu_management';
	import { t } from '$lib/i18n.svelte';
	import Thumb from '$lib/temu_management/Thumb.svelte';

	type Show = 'all' | 'alive' | 'dead' | 'todo' | 'removed';
	let show = $state<Show>('all');
	let search = $state('');
	let batch = $state<string>('');
	/** listing id → 'saving' | 'synced' | 'pending' | 'off' | error text */
	let saving = $state<Record<number, string>>({});
	let history = $state<{ id: number; edits: Edit[] } | null>(null);

	let r = $derived(tm.result!);
	let shows = $derived<[Show, string][]>([
		['all', t('全部', 'All')],
		['alive', t('在售（有 Temu SKU ID）', 'Live (has Temu SKU ID)')],
		['dead', t('未上架', 'Not live')],
		['todo', t('缺尺寸或重量', 'Missing size or weight')],
		['removed', t('表格里已删', 'Gone from sheet')]
	]);
	let batches = $derived([...new Set(r.listings.map((l) => l.batch).filter((b) => b !== null))].sort());

	const missing = (l: Listing) =>
		l.length_in === null || l.width_in === null || l.height_in === null || (l.weight_lb === null && l.weight_oz === null);

	let rows = $derived(
		r.listings.filter((l) => {
			if (batch && String(l.batch) !== batch) return false;
			if (search) {
				const want = search.trim().toUpperCase();
				if (!(l.name.toUpperCase().includes(want) || l.item_no.toUpperCase().includes(want) || l.temu_sku_id.includes(want) || String(l.listing_no) === want.replace('#', ''))) return false;
			}
			if (show === 'removed') return !l.in_sheet;
			if (!l.in_sheet) return false;
			if (show === 'alive') return l.alive;
			if (show === 'dead') return !l.alive;
			if (show === 'todo') return missing(l);
			return true;
		})
	);
	let current = $derived(r.listings.filter((l) => l.in_sheet));
	let done = $derived(current.filter((l) => !missing(l)).length);
	let alive = $derived(current.filter((l) => l.alive).length);

	async function save(l: Listing, changes: ListingChanges) {
		saving[l.id] = 'saving';
		try {
			const saved = await api.editListing(l.id, changes);
			applySaved(saved, Object.keys(changes) as (keyof Listing)[]);
			saving[l.id] = saved.sheet;
			if (tm.meta) tm.meta.specs_pending = r.listings.filter((x) => x.spec_dirty && x.in_sheet).length;
			if (history?.id === l.id) history = { id: l.id, edits: await api.listingEdits(l.id) };
			setTimeout(() => {
				if (saving[l.id] === 'synced' || saving[l.id] === 'off') delete saving[l.id];
			}, 2500);
		} catch (e) {
			saving[l.id] = e instanceof Error ? e.message : String(e);
		}
	}

	function num(l: Listing, field: 'length_in' | 'width_in' | 'height_in' | 'weight_lb' | 'weight_oz', e: Event) {
		const text = (e.currentTarget as HTMLInputElement).value.trim();
		const value = text === '' ? null : Number(text);
		if (value !== null && (!Number.isFinite(value) || value < 0)) {
			saving[l.id] = t('请输入不小于 0 的数字', 'Enter a number of 0 or more');
			return;
		}
		if (value === l[field]) return;
		save(l, { [field]: value });
	}

	async function showHistory(l: Listing) {
		if (history?.id === l.id) {
			history = null;
			return;
		}
		history = { id: l.id, edits: await api.listingEdits(l.id) };
	}

	const FIELD: Record<string, [string, string]> = {
		length_in: ['长 (in)', 'Length (in)'],
		width_in: ['宽 (in)', 'Width (in)'],
		height_in: ['高 (in)', 'Height (in)'],
		weight_lb: ['重量 lb', 'Weight lb'],
		weight_oz: ['重量 oz', 'Weight oz'],
			note: ['备注', 'Note'],
		alive: ['在售（旧）', 'Live (old)']
	};
	const fieldName = (f: string) => (FIELD[f] ? t(FIELD[f][0], FIELD[f][1]) : f);
	async function syncNow() {
		syncing = true;
		syncMsg = '';
		try {
			const out = await api.specsSync();
			syncMsg = t(`已同步：写入 ${out.pushed} 条，从表格更新 ${out.updated} 条。`, `Synced: ${out.pushed} written, ${out.updated} updated from the sheet.`);
			await load();
			await loadMeta();
		} catch (e) {
			syncMsg = e instanceof Error ? e.message : String(e);
		} finally {
			syncing = false;
		}
	}
	let syncing = $state(false);
	let syncMsg = $state('');

	const val = (v: string | null, f: string) =>
		v === null || v === '' ? '—' : f === 'alive' ? (v === '1' ? t('是', 'Yes') : t('否', 'No')) : v;
</script>

<svelte:head>
	<title>{t('Listing 管理 — Temu 管理', 'Listings — Temu management')}</title>
</svelte:head>

{#if tm.meta && !tm.meta.specs_on}
	<div class="banner">
		{t('尺寸和重量现在只存在这台电脑上，同事看不到。', 'Sizes and weights are only on this computer; coworkers can\'t see them. ')}
		<a href="/temu_management/settings">{t('设置“写回表格”', 'Set up "write back to the sheet"')}</a>{t('后，会存进 Google 表格的 Listing Specs 标签页，大家共用。', ' to keep them in the Google Sheet\'s Listing Specs tab, shared by everyone.')}
	</div>
{:else if tm.meta?.specs_pending}
	<div class="banner">
		{t(`${tm.meta.specs_pending} 个 listing 的修改还没写入表格。`, `${tm.meta.specs_pending} listing edits aren't in the sheet yet. `)}
		<button class="btn btn-ghost" style="padding:2px 10px" disabled={syncing} onclick={syncNow}>{syncing ? t('同步中…', 'Syncing…') : t('现在同步', 'Sync now')}</button>
	</div>
{/if}
{#if syncMsg}<div class="banner">{syncMsg}</div>{/if}

<div class="toolbar">
	<span class="seg" role="radiogroup" aria-label={t('范围', 'Scope')}>
		{#each shows as [k, label]}
			<label class="seg-opt"><input type="radio" name="show" checked={show === k} onchange={() => (show = k)} />{label}</label>
		{/each}
	</span>
	<label class="field">
		{t('批次', 'Batch')}
		<select class="input" bind:value={batch}>
			<option value="">{t('全部', 'All')}</option>
			{#each batches as b}<option value={String(b)}>{b}</option>{/each}
		</select>
	</label>
	<input class="input" style="width:240px" placeholder={t('# / 名称 / ITEM NO. / Temu SKU ID', '# / name / ITEM NO. / Temu SKU ID')} bind:value={search} />
	<span class="text-muted small">
		{t(`${rows.length} 个 · 在售 ${alive}/${current.length} · 尺寸重量已填 ${done}/${current.length}`, `${rows.length} shown · ${alive}/${current.length} live · size & weight filled ${done}/${current.length}`)}
	</span>
</div>

<div class="table-card table-wrap">
	<table class="table" style="min-width:1250px">
		<thead>
			<tr>
				<th>#</th>
				<th>Listing</th>
				<th>{t('组成', 'Contents')}</th>
				<th title={t('长 × 宽 × 高，英寸', 'Length × width × height, inches')}>{t('尺寸 L × W × H (in)', 'Size L × W × H (in)')}</th>
				<th>{t('重量', 'Weight')}</th>
				<th class="num" title={t('my168 上 Temu 订单卖出的 listing 数（按 Temu SKU ID 对应）', 'Listings sold on my168 Temu orders (matched by Temu SKU ID)')}>{t('7 / 30天售', 'Sold 7 / 30d')}</th>
				<th class="num" title={t('按当前电商现货能做几个（括号里含批发可售）', 'How many the current retail stock can make (in brackets: including wholesale on hand)')}>{t('NJ 可做', 'NJ can make')}</th>
				<th class="num" title={t('按当前电商现货能做几个（括号里含批发可售）', 'How many the current retail stock can make (in brackets: including wholesale on hand)')}>{t('CA 可做', 'CA can make')}</th>
				<th>{t('备注', 'Note')}</th>
				<th></th>
			</tr>
		</thead>
		<tbody>
			{#each rows as l (l.id)}
				<tr class:muted-row={!l.in_sheet} style="vertical-align:top">
					<td class="nowrap">{l.listing_no ?? '—'}<div class="text-muted small">B{l.batch ?? '—'}</div>{#if !l.in_sheet}<span class="tag tag-neutral">{t('表格已删', 'Gone')}</span>{/if}</td>
					<td style="min-width:240px">
						<div>{l.name}</div>
						<div class="small">
							{#if l.alive}<span class="tag tag-green">{t('在售', 'Live')}</span> <span class="text-muted">{l.temu_sku_id}</span>
							{:else}<span class="tag tag-neutral">{t('未上架', 'Not live')}</span> <span class="text-muted">{t('无 Temu SKU ID', 'No Temu SKU ID')}</span>{/if}
							<span class="text-muted">· {l.type}</span>
						</div>
						{#if l.warning}<div class="small" style="color:var(--color-danger, #b42318)">{l.warning}</div>{/if}
					</td>
					<td class="small" style="min-width:170px">
						{#each l.components as c}
							<div style="display:flex;gap:6px;align-items:center;margin-bottom:3px">
								<Thumb src={r.images[c.sku] ?? ''} alt={c.sku} size={32} />
								<span><span class="so">{c.sku}</span> × {c.units}</span>
							</div>
						{/each}
					</td>
					<td class="nowrap">
						<input class="input dim" type="number" min="0" step="0.01" placeholder="L" aria-label={t('长 (in)', 'Length (in)')} value={l.length_in ?? ''} onchange={(e) => num(l, 'length_in', e)} />
						×
						<input class="input dim" type="number" min="0" step="0.01" placeholder="W" aria-label={t('宽 (in)', 'Width (in)')} value={l.width_in ?? ''} onchange={(e) => num(l, 'width_in', e)} />
						×
						<input class="input dim" type="number" min="0" step="0.01" placeholder="H" aria-label={t('高 (in)', 'Height (in)')} value={l.height_in ?? ''} onchange={(e) => num(l, 'height_in', e)} />
					</td>
					<td class="nowrap">
						<input class="input dim" type="number" min="0" step="0.01" placeholder="lb" aria-label={t('重量 lb', 'Weight lb')} value={l.weight_lb ?? ''} onchange={(e) => num(l, 'weight_lb', e)} /> lb
						<input class="input dim" type="number" min="0" step="0.01" placeholder="oz" aria-label={t('重量 oz', 'Weight oz')} value={l.weight_oz ?? ''} onchange={(e) => num(l, 'weight_oz', e)} /> oz
						{#if l.weight_total_lb !== null}<div class="text-muted small">= {n(l.weight_total_lb, 3)} lb</div>{/if}
					</td>
					<td class="num nowrap">{#if l.temu_sku_id}{q(l.sold['7']) || '0'} / {q(l.sold['30']) || '0'}{:else}<span class="text-muted small" title={t('表格里没有 Temu SKU ID，对不上订单', 'No Temu SKU ID in the sheet, so orders cannot be matched')}>—</span>{/if}</td>
					<td class="num">{n(l.capacity.NJ.retail)}<div class="text-muted small">({n(l.capacity.NJ.with_wholesale)})</div></td>
					<td class="num">{n(l.capacity.CA.retail)}<div class="text-muted small">({n(l.capacity.CA.with_wholesale)})</div></td>
					<td>
						<input class="input" style="width:150px" value={l.note} aria-label={t('备注', 'Note')} onchange={(e) => e.currentTarget.value.trim() !== l.note && save(l, { note: e.currentTarget.value })} />
					</td>
					<td class="nowrap small">
						{#if saving[l.id] === 'saving'}<span class="text-muted">{t('保存中…', 'Saving…')}</span>
						{:else if saving[l.id] === 'synced'}<span class="tag tag-green" title={t('已存入表格 Listing Specs', 'Saved to the sheet (Listing Specs)')}>{t('已写入表格', 'In sheet')}</span>
						{:else if saving[l.id] === 'off'}<span class="tag tag-green">{t('已保存', 'Saved')}</span>
						{:else if saving[l.id] === 'pending' || l.spec_dirty}<span class="tag tag-amber" title={t('已存在本机，下次同步时写入表格', 'Saved on this computer; goes to the sheet on the next sync')}>{t('待写入表格', 'Not in sheet yet')}</span>
						{:else if saving[l.id]}<span class="tag tag-red" title={saving[l.id]}>{t('没保存', 'Not saved')}</span>{/if}
						<button class="btn btn-ghost" style="padding:2px 8px;font-size:12px" onclick={() => showHistory(l)}>{t('记录', 'History')}</button>
						{#if !missing(l)}<a class="btn btn-ghost" style="padding:2px 8px;font-size:12px" href="/temu_management/packing?listing={l.id}">{t('装箱', 'Pack')}</a>{/if}
					</td>
				</tr>
				{#if history?.id === l.id}
					<tr>
						<td colspan="10">
							{#if history.edits.length}
								<table class="table small" style="max-width:640px">
									<thead><tr><th>{t('时间', 'When')}</th><th>{t('字段', 'Field')}</th><th>{t('原值', 'Old')}</th><th>{t('新值', 'New')}</th></tr></thead>
									<tbody>
										{#each history.edits as e}
											<tr><td>{stamp(e.at)}{#if e.source === 'sheet'} <span class="tag tag-neutral">{t('来自表格', 'from sheet')}</span>{/if}</td><td>{fieldName(e.field)}</td><td>{val(e.old, e.field)}</td><td>{val(e.new, e.field)}</td></tr>
										{/each}
									</tbody>
								</table>
							{:else}
								<span class="text-muted small">{t('还没有改过。', 'No changes yet.')}</span>
							{/if}
						</td>
					</tr>
				{/if}
			{/each}
		</tbody>
	</table>
</div>
<p class="text-muted small">
	{t(
		'listing 本身（名称、组成、Temu SKU ID）在 Google 表格里改，点“只同步表格”读进来；表格里有 Temu SKU ID 的就算在售。尺寸、重量、备注在这里填，离开一格（或回车）就保存到数据库，每次修改都留记录；表格调整行顺序也不会丢。“可做”= 按 my168 电商可用能凑出几个（括号含批发可用），混装按最缺的 SKU 算。',
		'Edit the listings themselves (name, contents, Temu SKU ID) in the Google Sheet and click "Sync sheet only"; a listing with a Temu SKU ID in the sheet is live. Size, weight and note are entered here: each field saves to the database when you leave it (or press Enter), every change is logged, and they stay with the listing if rows move in the sheet. "Can make" = how many my168 retail stock can fill (in brackets: with wholesale); for mix sets the scarcest SKU decides.'
	)}
</p>

<style>
	.dim {
		width: 64px;
		padding: 3px 6px;
	}
</style>
