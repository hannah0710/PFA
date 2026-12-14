<script lang="ts">
	import { page } from '$app/state';
	import { tm, n } from '$lib/temu_management/state.svelte';
	import { api, type Listing, type PackPlan, type Parcel } from '$lib/api/temu_management';
	import { t } from '$lib/i18n.svelte';
	import Thumb from '$lib/temu_management/Thumb.svelte';

	let r = $derived(tm.result!);
	const ready = (l: Listing) =>
		l.length_in !== null && l.width_in !== null && l.height_in !== null && (l.weight_lb !== null || l.weight_oz !== null);

	let search = $state('');
	let listingId = $state<number | null>(Number(page.url.searchParams.get('listing')) || null);
	let sets = $state(Number(page.url.searchParams.get('sets')) || 2);
	let plan = $state<PackPlan | null>(null);
	let error = $state('');
	let loading = $state(false);

	let choices = $derived(
		r.listings
			.filter((l) => l.in_sheet)
			.filter((l) => {
				if (!search) return true;
				const want = search.trim().toUpperCase();
				return l.name.toUpperCase().includes(want) || l.item_no.toUpperCase().includes(want) || l.temu_sku_id.includes(want) || String(l.listing_no) === want.replace('#', '');
			})
	);
	let chosen = $derived(r.listings.find((l) => l.id === listingId) ?? null);

	async function calc() {
		plan = null;
		error = '';
		if (!chosen) return;
		if (!ready(chosen)) {
			error = t('这个 listing 还没填尺寸和重量。请先在 Listing 管理里填写。', 'This listing has no size and weight yet. Fill them in on the Listings page first.');
			return;
		}
		if (!Number.isInteger(sets) || sets < 1 || sets > 500) {
			error = t('套数要在 1–500 之间的整数', 'Sets must be a whole number from 1 to 500');
			return;
		}
		loading = true;
		try {
			plan = await api.pack(chosen.id, sets);
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}

	// Recalculate when the listing, the number of sets, or the listing's size changes.
	$effect(() => {
		void [listingId, sets, chosen?.length_in, chosen?.width_in, chosen?.height_in, chosen?.weight_lb, chosen?.weight_oz];
		calc();
	});

	const dims = (p: Parcel) => `${p.length} × ${p.width} × ${p.height}`;
	const fmt = (x: number) => (Number.isInteger(x) ? String(x) : x.toFixed(2).replace(/0+$/, ''));
</script>

<svelte:head>
	<title>{t('多套装箱估算 — Temu 管理', 'Multi-set packing — Temu management')}</title>
</svelte:head>

<div class="card" style="margin-bottom:var(--space-4)">
	<div class="card-kicker">{t('一个客户买同一个 listing 多套', 'One customer buys several sets of one listing')}</div>
	<div style="display:flex;gap:var(--space-3);flex-wrap:wrap;align-items:flex-end">
		<label class="field" style="flex-direction:column;align-items:flex-start">
			<span class="small">{t('找 listing', 'Find a listing')}</span>
			<input class="input" style="width:220px" placeholder={t('# / 名称 / ITEM NO. / Temu SKU ID', '# / name / ITEM NO. / Temu SKU ID')} bind:value={search} />
		</label>
		<label class="field" style="flex-direction:column;align-items:flex-start">
			<span class="small">Listing</span>
			<select class="input" style="width:420px;max-width:100%" bind:value={listingId}>
				<option value={null}>{t('— 选一个 —', '— pick one —')}</option>
				{#each choices as l (l.id)}
					<option value={l.id}>#{l.listing_no} {l.name}{ready(l) ? '' : t('（未填尺寸重量）', ' (no size/weight)')}</option>
				{/each}
			</select>
		</label>
		<label class="field" style="flex-direction:column;align-items:flex-start">
			<span class="small">{t('套数', 'Sets')}</span>
			<input class="input" type="number" min="1" max="500" step="1" style="width:100px" bind:value={sets} />
		</label>
	</div>
	{#if chosen}
		<div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:var(--space-3)">
			{#each chosen.components as c}
				<div style="text-align:center" class="small">
					<Thumb src={r.images[c.sku] ?? ''} alt={c.sku} size={72} />
					<div><span class="so">{c.sku}</span> × {c.units}</div>
				</div>
			{/each}
		</div>
		<p class="small text-muted" style="margin-bottom:0">
			{t('每套：', 'One set: ')}
			{#if ready(chosen)}
				{fmt(chosen.length_in!)} × {fmt(chosen.width_in!)} × {fmt(chosen.height_in!)} in · {fmt(chosen.weight_total_lb ?? 0)} lb
			{:else}
				{t('还没填', 'not filled in')}
			{/if}
			· <a href="/temu_management/listings">{t('去 Listing 管理修改', 'edit on the Listings page')}</a>
		</p>
	{/if}
</div>

{#if error}<div class="banner error">{error}</div>{/if}
{#if loading && !plan}<div class="text-muted">{t('计算中…', 'Calculating…')}</div>{/if}

{#if plan}
	<div class="grid-cards" style="grid-template-columns:repeat(auto-fit,minmax(170px,1fr));margin-bottom:var(--space-4)">
		<div class="card" style="padding:var(--space-3)">
			<div class="card-kicker">{t('计费重量合计', 'Billable weight')}</div>
			<div style="font-size:26px;font-weight:600">{n(plan.billable_lb)} lb</div>
			<div class="small text-muted">{t(`${plan.parcels.length} 个包裹`, `${plan.parcels.length} parcel${plan.parcels.length > 1 ? 's' : ''}`)}</div>
		</div>
		<div class="card" style="padding:var(--space-3)">
			<div class="card-kicker">{t('实际重量', 'Actual weight')}</div>
			<div style="font-size:26px;font-weight:600">{fmt(plan.actual_lb)} lb</div>
		</div>
		<div class="card" style="padding:var(--space-3)">
			<div class="card-kicker">{t('每套单独发', 'Each set shipped alone')}</div>
			<div style="font-size:26px;font-weight:600">{n(plan.separately_billable_lb)} lb</div>
			<div class="small text-muted">{t(`${plan.sets} 张面单 × ${plan.single_set.billable_lb} lb`, `${plan.sets} waybills × ${plan.single_set.billable_lb} lb`)}</div>
		</div>
		<div class="card" style="padding:var(--space-3)">
			<div class="card-kicker">{t('合箱省下', 'Saved by packing together')}</div>
			<div style="font-size:26px;font-weight:600;color:{plan.saved_lb > 0 ? 'var(--color-success, #067647)' : 'inherit'}">{n(plan.saved_lb)} lb</div>
		</div>
	</div>

	<div class="card-kicker">{t('建议装法', 'Suggested packing')}</div>
	{#each plan.parcels as p, i}
		<div class="card" style="margin-bottom:var(--space-3)">
			<div style="display:flex;gap:var(--space-6);flex-wrap:wrap;align-items:center">
				<div>
					<div class="small text-muted">{plan.parcels.length > 1 ? t(`包裹 ${i + 1}`, `Parcel ${i + 1}`) : t('一个包裹', 'One parcel')} · {t(`${p.sets} 套`, `${p.sets} sets`)}</div>
					<div style="font-size:22px;font-weight:600">{dims(p)} in</div>
					<div class="small">{t('长 × 宽 × 高（已含外箱余量，按整英寸）', 'L × W × H (with box allowance, whole inches)')}</div>
				</div>
				<div class="small">
					<div>{t('摆法：', 'Layout: ')}<b>{p.grid[0]} × {p.grid[1]} × {p.grid[2]}</b> {t('套（沿长 × 宽 × 高）', 'sets (along L × W × H)')}{#if p.spare_slots}{t(`，最上层空 ${p.spare_slots} 格需填充`, `; ${p.spare_slots} empty slot(s) on top to fill`)}{/if}</div>
					<div>{t('每套朝向：', 'Each set turned so its ')}{fmt(p.set_turned[0])} × {fmt(p.set_turned[1])} × {fmt(p.set_turned[2])} in {t('对着外箱的长 × 宽 × 高', 'runs along the box L × W × H')}</div>
					<div>{t('实重', 'Actual')} {fmt(p.actual_lb)} lb · {t('体积重', 'Dimensional')} {fmt(p.dim_lb)} lb → {t('计费', 'billable')} <b>{p.billable_lb} lb</b></div>
					<div class="text-muted">{t('长 + 周长', 'Length + girth')} {p.length_girth} in</div>
				</div>
			</div>
		</div>
	{/each}

	{#if plan.alternatives.length}
		<details style="margin-top:var(--space-2)">
			<summary class="small">{t('其他装法（单个包裹）', 'Other ways (one parcel)')}</summary>
			<div class="table-card table-wrap" style="margin-top:var(--space-2)">
				<table class="table small">
					<thead><tr><th>{t('外箱 L × W × H (in)', 'Box L × W × H (in)')}</th><th>{t('摆法', 'Layout')}</th><th class="num">{t('空格', 'Empty')}</th><th class="num">{t('体积重', 'Dim lb')}</th><th class="num">{t('计费', 'Billable')}</th><th class="num">{t('长 + 周长', 'L + girth')}</th></tr></thead>
					<tbody>
						{#each plan.alternatives as p}
							<tr><td>{dims(p)}</td><td>{p.grid.join(' × ')}</td><td class="num">{p.spare_slots}</td><td class="num">{fmt(p.dim_lb)}</td><td class="num">{p.billable_lb} lb</td><td class="num">{p.length_girth}</td></tr>
						{/each}
					</tbody>
				</table>
			</div>
		</details>
	{/if}

	<p class="text-muted small">
		{t(
			`计费重量 = 实重和体积重（长 × 宽 × 高 ÷ ${plan.limits.dim_divisor}）取大，向上取整到磅。在所有摆法里选计费重量最小的，相同时选长 + 周长更小的。外箱每边加 ${plan.limits.padding_in} in、自重 ${plan.limits.box_weight_lb} lb；单包上限：最长边 ${plan.limits.max_length_in} in、长 + 周长 ${plan.limits.max_length_girth_in} in、${plan.limits.max_weight_lb} lb，超过就拆包。这些在“设置 → 装箱”里改。`,
			`Billable weight = the larger of actual and dimensional weight (L × W × H ÷ ${plan.limits.dim_divisor}), rounded up to a pound. Of every layout, the one with the lowest billable weight is chosen, then the smallest length + girth. Box allowance ${plan.limits.padding_in} in per side, box weight ${plan.limits.box_weight_lb} lb; parcel limits: longest side ${plan.limits.max_length_in} in, length + girth ${plan.limits.max_length_girth_in} in, ${plan.limits.max_weight_lb} lb, beyond which the sets are split. Change these under Settings → Packing.`
		)}
	</p>
{:else if !chosen && !error}
	<p class="text-muted">{t('选一个 listing、填套数，就算出最省运费的装法。', 'Pick a listing and the number of sets to get the cheapest way to pack them.')}</p>
{/if}
