<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Settings, type SettingField } from '$lib/api/pfacom';
	import { pc, load, loadMeta } from '$lib/pfacom/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let current = $state<Settings>({});
	let defaults = $state<Settings>({});
	let saved = $state<Settings>({});
	let message = $state('');
	let error = $state('');
	let noMeta = $state(false);

	let dirty = $derived(JSON.stringify(current) !== JSON.stringify(saved));

	onMount(async () => {
		if (!pc.meta) noMeta = !(await loadMeta());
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

	function changed(f: SettingField): boolean {
		return JSON.stringify(current[f.name]) !== JSON.stringify(defaults[f.name]);
	}

	const isDate = (v: unknown) => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v);
</script>

<svelte:head>
	<title>{t('设置 — PFA.com 订单', 'Settings — PFA.com orders')}</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}
{#if message}<div class="banner ok">{message}</div>{/if}
{#if noMeta && !pc.meta}
	<div class="banner error">{t('读不到设置项，请刷新页面；如果刚更新过代码，请重启 ./pfa web。', "Couldn't read the settings; refresh the page. If the code was just updated, restart ./pfa web.")}</div>
{/if}

{#each pc.meta?.settings_groups ?? [] as g}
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
					{:else if typeof defaults[f.name] === 'number'}
						<input id={f.name} class="input" type="number" style="width:110px" bind:value={current[f.name]} />
						<span class="small">{f.unit}</span>
					{:else if isDate(defaults[f.name])}
						<input id={f.name} class="input" type="date" bind:value={current[f.name]} />
					{:else}
						<input id={f.name} class="input" style="width:100%;max-width:460px" bind:value={current[f.name]} />
					{/if}
					<div class="text-muted small" style="margin-top:4px">{f.help}{t('（默认：', ' (default: ')}{String(defaults[f.name]) || t('空', 'empty')}{t('）', ')')}</div>
				</div>
			</div>
		{/each}
	</div>
{/each}

<div style="display:flex;gap:var(--space-2);flex-wrap:wrap;margin-top:var(--space-3)">
	<button class="btn" disabled={!dirty} onclick={() => run(() => api.saveSettings(current), t('已保存，页面已按新设置重算。', 'Saved; the pages are recomputed with the new settings.'))}>{t('保存', 'Save')}</button>
	<button class="btn btn-ghost" onclick={() => run(api.resetSettings, t('已恢复默认。', 'Defaults restored.'))}>{t('恢复默认', 'Restore defaults')}</button>
</div>
<p class="text-muted small">{t('除"拉数并发"在下次拉取时生效外，其余保存后马上按已拉的数据重算。', 'Except "Pull concurrency", which applies from the next pull, saving recomputes right away from the data already pulled.')}</p>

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
