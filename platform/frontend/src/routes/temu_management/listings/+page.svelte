<script lang="ts">
	import { tm, n, applySaved, stamp } from '$lib/temu_management/state.svelte';
	import { api, type Edit, type Listing, type ListingChanges } from '$lib/api/temu_management';
	import { t } from '$lib/i18n.svelte';

	type Show = 'all' | 'alive' | 'dead' | 'todo';
	let show = $state<Show>('all');
	let search = $state('');
	let batch = $state<string>('');
	/** listing_no → 'saving' | 'saved' | error text */
	let saving = $state<Record<number, string>>({});
	let history = $state<{ no: number; edits: Edit[] } | null>(null);

	let r = $derived(tm.result!);
	let shows = $derived<[Show, string][]>([
		['all', t('全部', 'All')],
		['alive', t('在售', 'Live')],
		['dead', t('已下架', 'Not live')],
		['todo', t('缺尺寸或重量', 'Missing size or weight')]
	]);
	let batches = $derived([...new Set(r.listings.map((l) => l.batch).filter((b) => b !== null))].sort());

	const missing = (l: Listing) =>
		l.length_in === null || l.width_in === null || l.height_in === null || (l.weight_lb === null && l.weight_oz === null);

	let rows = $derived(
		r.listings.filter((l) => {
			if (batch && String(l.batch) !== batch) return false;
			if (search) {
				const want = search.trim().toUpperCase();
				if (!(l.name.toUpperCase().includes(want) || l.item_no.toUpperCase().includes(want) || l.temu_sku_id.includes(want) || String(l.listing_no) === want)) return false;
			}
			if (show === 'alive') return l.alive;
			if (show === 'dead') return !l.alive;
			if (show === 'todo') return missing(l);
			return true;
		})
	);
	let done = $derived(r.listings.filter((l) => !missing(l)).length);
	let alive = $derived(r.listings.filter((l) => l.alive).length);

	async function save(l: Listing, changes: ListingChanges) {
		saving[l.listing_no] = 'saving';
		try {
			applySaved(await api.editListing(l.listing_no, changes), Object.keys(changes) as (keyof Listing)[]);
			saving[l.listing_no] = 'saved';
			if (history?.no === l.listing_no) history = { no: l.listing_no, edits: await api.listingEdits(l.listing_no) };
			setTimeout(() => {
				if (saving[l.listing_no] === 'saved') delete saving[l.listing_no];
			}, 2500);
		} catch (e) {
			saving[l.listing_no] = e instanceof Error ? e.message : String(e);
		}
	}

	function num(l: Listing, field: 'length_in' | 'width_in' | 'height_in' | 'weight_lb' | 'weight_oz', e: Event) {
		const text = (e.currentTarget as HTMLInputElement).value.trim();
		const value = text === '' ? null : Number(text);
		if (value !== null && (!Number.isFinite(value) || value < 0)) {
			saving[l.listing_no] = t('请输入不小于 0 的数字', 'Enter a number of 0 or more');
			return;
		}
		if (value === l[field]) return;
		save(l, { [field]: value });
	}

	async function showHistory(l: Listing) {
		if (history?.no === l.listing_no) {
			history = null;
			return;
		}
		history = { no: l.listing_no, edits: await api.listingEdits(l.listing_no) };
	}

	const FIELD: Record<string, [string, string]> = {
		length_in: ['长 (in)', 'Length (in)'],
		width_in: ['宽 (in)', 'Width (in)'],
		height_in: ['高 (in)', 'Height (in)'],
		weight_lb: ['重量 lb', 'Weight lb'],
		weight_oz: ['重量 oz', 'Weight oz'],
		alive: ['在售', 'Live'],
		note: ['备注', 'Note']
	};
	const fieldName = (f: string) => (FIELD[f] ? t(FIELD[f][0], FIELD[f][1]) : f);
	const val = (v: string | null, f: string) =>
		v === null || v === '' ? '—' : f === 'alive' ? (v === '1' ? t('是', 'Yes') : t('否', 'No')) : v;
</script>

<svelte:head>
	<title>{t('Listing 管理 — Temu 管理', 'Listings — Temu management')}</title>
</svelte:head>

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
		{t(`${rows.length} 个 · 在售 ${alive}/${r.listings.length} · 尺寸重量已填 ${done}/${r.listings.length}`, `${rows.length} shown · ${alive}/${r.listings.length} live · size & weight filled ${done}/${r.listings.length}`)}
	</span>
</div>

<div class="table-card table-wrap">
	<table class="table" style="min-width:1250px">
		<thead>
			<tr>
				<th>#</th>
				<th>{t('在售', 'Live')}</th>
				<th>Listing</th>
				<th>{t('组成', 'Contents')}</th>
				<th title={t('长 × 宽 × 高，英寸', 'Length × width × height, inches')}>{t('尺寸 L × W × H (in)', 'Size L × W × H (in)')}</th>
				<th>{t('重量', 'Weight')}</th>
				<th class="num" title={t('按当前电商现货能做几个（括号里含批发可售）', 'How many the current retail stock can make (in brackets: including wholesale on hand)')}>{t('NJ 可做', 'NJ can make')}</th>
				<th class="num" title={t('按当前电商现货能做几个（括号里含批发可售）', 'How many the current retail stock can make (in brackets: including wholesale on hand)')}>{t('CA 可做', 'CA can make')}</th>
				<th>{t('备注', 'Note')}</th>
				<th></th>
			</tr>
		</thead>
		<tbody>
			{#each rows as l (l.listing_no)}
				<tr class:muted-row={!l.alive} style="vertical-align:top">
					<td class="nowrap">{l.listing_no}<div class="text-muted small">B{l.batch ?? '—'}</div></td>
					<td>
						<input
							type="checkbox"
							aria-label={t(`#${l.listing_no} 在售`, `#${l.listing_no} live`)}
							checked={l.alive}
							onchange={(e) => save(l, { alive: e.currentTarget.checked })}
						/>
					</td>
					<td style="min-width:240px">
						<div>{l.name}</div>
						<div class="text-muted small">{l.temu_sku_id || t('无 Temu SKU ID', 'No Temu SKU ID')} · {l.type}</div>
						{#if l.warning}<div class="small" style="color:var(--color-danger, #b42318)">{l.warning}</div>{/if}
					</td>
					<td class="small" style="min-width:150px">
						{#each l.components as c}<div><span class="so">{c.sku}</span> × {c.units}</div>{/each}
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
					<td class="num">{n(l.capacity.NJ.retail)}<div class="text-muted small">({n(l.capacity.NJ.with_wholesale)})</div></td>
					<td class="num">{n(l.capacity.CA.retail)}<div class="text-muted small">({n(l.capacity.CA.with_wholesale)})</div></td>
					<td>
						<input class="input" style="width:150px" value={l.note} aria-label={t('备注', 'Note')} onchange={(e) => e.currentTarget.value.trim() !== l.note && save(l, { note: e.currentTarget.value })} />
					</td>
					<td class="nowrap small">
						{#if saving[l.listing_no] === 'saving'}<span class="text-muted">{t('保存中…', 'Saving…')}</span>
						{:else if saving[l.listing_no] === 'saved'}<span class="tag tag-green">{t('已保存', 'Saved')}</span>
						{:else if saving[l.listing_no]}<span class="tag tag-red" title={saving[l.listing_no]}>{t('没保存', 'Not saved')}</span>{/if}
						<button class="btn btn-ghost" style="padding:2px 8px;font-size:12px" onclick={() => showHistory(l)}>{t('记录', 'History')}</button>
					</td>
				</tr>
				{#if history?.no === l.listing_no}
					<tr>
						<td colspan="10">
							{#if history.edits.length}
								<table class="table small" style="max-width:640px">
									<thead><tr><th>{t('时间', 'When')}</th><th>{t('字段', 'Field')}</th><th>{t('原值', 'Old')}</th><th>{t('新值', 'New')}</th></tr></thead>
									<tbody>
										{#each history.edits as e}
											<tr><td>{stamp(e.at)}</td><td>{fieldName(e.field)}</td><td>{val(e.old, e.field)}</td><td>{val(e.new, e.field)}</td></tr>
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
		'改完一格离开（或回车）就自动保存到数据库，每次修改都留记录。“可做”= 按当前电商现货能凑出几个这个 listing（括号含批发可售），混装按每个 SKU 的件数取最少。',
		'Each field saves to the database as soon as you leave it (or press Enter), and every change is logged. "Can make" = how many of this listing the current retail stock can fill (in brackets: including wholesale on hand); for mix sets, the scarcest SKU decides.'
	)}
</p>

<style>
	.dim {
		width: 64px;
		padding: 3px 6px;
	}
</style>
