<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Settings, type SettingField } from '$lib/api/temu_management';
	import { tm, load, loadMeta, syncSheet, stamp } from '$lib/temu_management/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let current = $state<Settings>({});
	let defaults = $state<Settings>({});
	let saved = $state<Settings>({});
	let message = $state('');
	let error = $state('');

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

	const changed = (f: SettingField) => JSON.stringify(current[f.name]) !== JSON.stringify(defaults[f.name]);
</script>

<svelte:head>
	<title>{t('设置 — Temu 管理', 'Settings — Temu management')}</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}
{#if message}<div class="banner ok">{message}</div>{/if}

<div class="card" style="margin-bottom:var(--space-3)">
	<div class="card-kicker">{t('数据从哪里来', 'Where the data comes from')}</div>
	<ul class="small" style="margin:0 0 var(--space-2);padding-left:18px">
		<li>
			{t('SKU 和 listing：Google 表格', 'SKUs and listings: the Google Sheet')}
			{#if tm.meta}<a href={tm.meta.sheet_url} target="_blank" rel="noopener">{t('打开表格', 'open it')}</a>{/if}
			{t('（只读；Summary 页的 ITEM NO. 是 SKU，Listing 页每行一个 listing）。', ' (read only; Summary ITEM NO. are the SKUs, each Listing row is a listing).')}
			{#if tm.result?.sync}{t(`上次读取 ${stamp(tm.result.sync.at)}：${tm.result.sync.products} 个 SKU，${tm.result.sync.listings} 个 listing。`, `Last read ${stamp(tm.result.sync.at)}: ${tm.result.sync.products} SKUs, ${tm.result.sync.listings} listings.`)}{/if}
		</li>
		<li>{t('库存：my168.com 线上库存（NJ(Heller)、CA）。', 'Stock: my168.com online stock (NJ(Heller), CA).')}</li>
		<li>{t('销量：my168.com 线上订单里的 Temu 订单。', 'Sales: the Temu orders in my168.com online orders.')}</li>
	</ul>
	<button class="btn btn-ghost" disabled={tm.syncing || tm.job?.status === 'running'} onclick={syncSheet}>{tm.syncing ? t('读取中…', 'Reading…') : t('现在读取表格', 'Read the sheet now')}</button>
	{#if tm.meta}
		<p class="text-muted small" style="margin-bottom:0">{t('数据库：', 'Database: ')}<span class="code">{tm.meta.db_path}</span>{t('（listing 填写的信息和修改记录、每次库存拉取、所有读到的订单都存在这里）', ' (listing entries and their change log, every stock pull and every order read are kept here)')}</p>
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
						<input id={f.name} class="input" type="number" step="any" style="width:110px" bind:value={current[f.name]} />
						<span class="small">{f.unit}</span>
					{:else}
						<input id={f.name} class="input" style="width:100%;max-width:620px" bind:value={current[f.name]} />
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
