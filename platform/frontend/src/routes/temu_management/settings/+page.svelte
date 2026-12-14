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
			await loadMeta();
			await load();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	// Sheet sync (sizes & weights → the Listing Specs tab)
	let code = $state('');
	let showCode = $state(false);
	let copied = $state(false);
	let pushing = $state(false);
	let specsMsg = $state('');
	let specsErr = $state('');

	async function toggleCode() {
		showCode = !showCode;
		if (showCode && !code) code = (await api.specsScript()).code;
	}
	async function copyCode() {
		if (!code) code = (await api.specsScript()).code;
		try {
			await navigator.clipboard.writeText(code);
			copied = true;
			setTimeout(() => (copied = false), 2500);
		} catch {
			showCode = true;
		}
	}
	async function specsAction(kind: 'push' | 'sync') {
		specsMsg = specsErr = '';
		pushing = true;
		try {
			if (kind === 'push') {
				const out = await api.specsPushAll();
				specsMsg = t(`已把 ${out.written} 个 listing 的尺寸重量写进表格的 Listing Specs 标签页。`, `Wrote ${out.written} listings' sizes and weights to the sheet's Listing Specs tab.`);
			} else {
				const out = await api.specsSync();
				specsMsg = t(`已同步：写入 ${out.pushed} 条，从表格读回 ${out.rows} 条、更新 ${out.updated} 条。`, `Synced: ${out.pushed} written; ${out.rows} read from the sheet, ${out.updated} updated.`);
			}
			await load();
			await loadMeta();
		} catch (e) {
			specsErr = e instanceof Error ? e.message : String(e);
		} finally {
			pushing = false;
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
	<div class="card-kicker">{t('尺寸重量写回 Google 表格（大家共用一份）', 'Sizes & weights in the Google Sheet (one shared copy)')}</div>
	<p class="small" style="margin-top:0">
		{t(
			'设好之后，表格里会多两个标签页：Listing Specs（每个 listing 一行，是尺寸重量的唯一来源）和 Listing Spec Log（每次修改一行）。原有标签页和列都不动。在网页上改，会马上写进表格；在表格里直接改，下次同步会读回来。每个同事的工具填同一个网址和密钥，就看到同一份数据。',
			'Once set up, the sheet gets two new tabs: Listing Specs (one row per listing, the one source of truth for sizes and weights) and Listing Spec Log (one row per change). Existing tabs and columns are left alone. Edits on this page go to the sheet at once; edits typed straight into the sheet come back on the next sync. Every coworker enters the same URL and secret and sees the same data.'
		)}
	</p>
	<ol class="small" style="list-style:decimal;padding-left:22px;margin:0 0 var(--space-2)">
		<li>{t('打开表格 → 扩展程序 → Apps Script。', 'Open the sheet → Extensions → Apps Script.')}</li>
		<li>
			{t('删掉里面原有的代码，贴上这段脚本：', 'Replace any code there with this script: ')}
			<button class="btn btn-ghost" style="padding:2px 10px" onclick={copyCode}>{copied ? t('已复制', 'Copied') : t('复制脚本', 'Copy the script')}</button>
			<button class="btn btn-ghost" style="padding:2px 10px" onclick={toggleCode}>{showCode ? t('收起', 'Hide') : t('查看', 'View')}</button>
		</li>
		<li>{t("把脚本里的 TOKEN = 'CHANGE-ME…' 改成一串只有你们知道的长密码，保存。", "Change TOKEN = 'CHANGE-ME…' in the script to a long secret only your team knows, and save.")}</li>
		<li>{t('部署 → 新建部署 → 类型选“网页应用”，执行身份“我”，谁可以访问“任何人”→ 部署，按提示授权。', "Deploy → New deployment → type 'Web app', execute as 'Me', who has access 'Anyone' → Deploy, and authorize when asked.")}</li>
		<li>{t('把网页应用网址和那串密码填到下面“表格同步”里，保存。', "Paste the web app URL and the secret under 'Sheet sync' below, and save.")}</li>
		<li>{t('第一次：点“把现有尺寸重量全部写入表格”。同事只需做第 5 步，然后点“只同步表格”。', "First time only: click 'Write all sizes & weights to the sheet'. Coworkers only do step 5, then 'Sync sheet only'.")}</li>
	</ol>
	{#if showCode}
		<pre class="small" style="max-height:320px;overflow:auto;background:var(--color-surface-2, #f6f6f6);padding:var(--space-2);border-radius:6px">{code}</pre>
	{/if}
	<div style="display:flex;gap:var(--space-2);flex-wrap:wrap">
		<button class="btn" disabled={!tm.meta?.specs_on || pushing} onclick={() => specsAction('push')}>{t('把现有尺寸重量全部写入表格', 'Write all sizes & weights to the sheet')}</button>
		<button class="btn btn-ghost" disabled={!tm.meta?.specs_on || pushing} onclick={() => specsAction('sync')}>{pushing ? t('处理中…', 'Working…') : t('现在同步', 'Sync now')}</button>
		{#if tm.meta && !tm.meta.specs_on}<span class="small text-muted" style="align-self:center">{t('先在下面填好网址和密钥并保存。', 'Fill in the URL and secret below and save first.')}</span>{/if}
	</div>
	{#if specsMsg}<div class="banner ok" style="margin-top:var(--space-2)">{specsMsg}</div>{/if}
	{#if specsErr}<div class="banner error" style="margin-top:var(--space-2)">{specsErr}</div>{/if}
</div>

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
					{:else if f.name.endsWith('token')}
						<input id={f.name} class="input" type="password" autocomplete="off" style="width:100%;max-width:360px" bind:value={current[f.name]} />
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
