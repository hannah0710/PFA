<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type ImportResult, type Settings, type SettingField } from '$lib/api/temu_management';
	import { tm, load, loadMeta } from '$lib/temu_management/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let current = $state<Settings>({});
	let defaults = $state<Settings>({});
	let saved = $state<Settings>({});
	let message = $state('');
	let error = $state('');
	let importing = $state(false);
	let imported = $state<ImportResult | null>(null);

	let dirty = $derived(JSON.stringify(current) !== JSON.stringify(saved));

	onMount(async () => {
		if (!tm.meta) await loadMeta();
		const s = await api.settings();
		current = structuredClone(s.current);
		saved = structuredClone(s.current);
		defaults = s.defaults;
	});

	async function run(action: () => Promise<{ current: Settings; defaults: Settings }>, done: string) {
		error = message = '';
		try {
			const s = await action();
			current = structuredClone(s.current);
			saved = structuredClone(s.current);
			message = done;
			await load();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	async function upload(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		if (!file) return;
		error = message = '';
		imported = null;
		importing = true;
		try {
			imported = await api.importWorkbook(file);
			await load();
		} catch (err) {
			error = err instanceof Error ? err.message : String(err);
		} finally {
			importing = false;
			input.value = '';
		}
	}

	const changed = (f: SettingField) => JSON.stringify(current[f.name]) !== JSON.stringify(defaults[f.name]);
</script>

<svelte:head>
	<title>{t('设置 — Temu 管理', 'Settings — Temu management')}</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}
{#if message}<div class="banner ok">{message}</div>{/if}

<div class="card" style="margin-bottom:var(--space-3)">
	<div class="card-kicker">{t('导入 Temu 选品表', 'Import the Temu catalog')}</div>
	<p class="small" style="margin-top:0">
		{t(
			'上传 Temu选品.xlsx：Summary 页的 ITEM NO. 是要看库存的 SKU，Listing 页每一行是一个 listing（# 是编号，ITEM NO. 用 + 连接表示混装）。重新导入只更新表里的内容，已经填的尺寸、重量、在售、备注都保留。',
			"Upload Temu选品.xlsx: the Summary sheet's ITEM NO. are the SKUs to watch; each Listing row is a listing (# numbers it; ITEM NO. joined with + is a mix set). Re-importing updates what the workbook says and keeps the size, weight, live and note already entered."
		)}
	</p>
	<input type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" disabled={importing} onchange={upload} />
	{#if importing}<span class="text-muted small">{t('导入中…', 'Importing…')}</span>{/if}
	{#if imported}
		<div class="banner ok" style="margin-top:var(--space-2)">
			{t(
				`已导入 ${imported.products} 个 SKU、${imported.listings} 个 listing（新增 ${imported.new_listings}，更新 ${imported.updated_listings}）。`,
				`Imported ${imported.products} SKUs and ${imported.listings} listings (${imported.new_listings} new, ${imported.updated_listings} updated).`
			)}
		</div>
		{#each imported.warnings as w}<div class="banner">{w}</div>{/each}
	{/if}
	{#if tm.meta}
		<p class="text-muted small" style="margin-bottom:0">{t('数据库：', 'Database: ')}<span class="code">{tm.meta.db_path}</span>{t('（listing 信息、修改记录和每次拉取的库存都存在这里）', ' (listing details, their change log and every stock pull are kept here)')}</p>
	{/if}
</div>

{#each tm.meta?.settings_groups ?? [] as g}
	<div class="card" style="margin-bottom:var(--space-3)">
		<div class="card-kicker">{g.group}</div>
		{#each g.fields as f}
			<div class="row">
				<label for={f.name} style="font-size:13px;padding-top:6px">
					{f.label}
					{#if changed(f)}<span class="tag tag-accent" style="margin-left:4px">{t('已改', 'Changed')}</span>{/if}
				</label>
				<div>
					{#if current[f.name] === undefined}
						<span class="text-muted small">{t('加载中…', 'Loading…')}</span>
					{:else if typeof defaults[f.name] === 'boolean'}
						<input id={f.name} type="checkbox" bind:checked={current[f.name] as boolean} />
					{:else if typeof defaults[f.name] === 'number'}
						<input id={f.name} class="input" type="number" style="width:110px" bind:value={current[f.name]} />
						<span class="small">{f.unit}</span>
					{:else}
						<input id={f.name} class="input" style="width:100%;max-width:460px" bind:value={current[f.name]} />
					{/if}
					<div class="text-muted small" style="margin-top:4px">{f.help}{t('（默认：', ' (default: ')}{String(defaults[f.name])}{t('）', ')')}</div>
				</div>
			</div>
		{/each}
	</div>
{/each}

<div style="display:flex;gap:var(--space-2);flex-wrap:wrap;margin-top:var(--space-3)">
	<button class="btn" disabled={!dirty} onclick={() => run(() => api.saveSettings(current), t('已保存，建议已按新设置重算。', 'Saved; suggestions recomputed with the new settings.'))}>{t('保存', 'Save')}</button>
	<button class="btn btn-ghost" onclick={() => run(api.resetSettings, t('已恢复默认。', 'Defaults restored.'))}>{t('恢复默认', 'Restore defaults')}</button>
</div>

<style>
	.row {
		display: grid;
		grid-template-columns: minmax(160px, 220px) 1fr;
		gap: var(--space-3);
		align-items: start;
		padding: var(--space-2) 0;
		border-top: 1px solid var(--color-divider);
	}
	@media (max-width: 640px) {
		.row {
			grid-template-columns: 1fr;
		}
	}
</style>
