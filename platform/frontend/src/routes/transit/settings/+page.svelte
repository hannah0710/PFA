<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Settings, type SettingField } from '$lib/api/transit';
	import { tr, load, loadMeta } from '$lib/transit/state.svelte';

	const WEEK = ['一', '二', '三', '四', '五', '六', '日'];

	let current = $state<Settings>({});
	let defaults = $state<Settings>({});
	let saved = $state<Settings>({});
	let message = $state('');
	let error = $state('');
	let noMeta = $state(false);

	let dirty = $derived(JSON.stringify(current) !== JSON.stringify(saved));
	let capacity = $derived((current.capacity ?? {}) as Record<string, number[]>);
	// Warehouses that can get their own row: the ones in this pull and the ones
	// already set.
	let known = $derived(
		Array.from(new Set([...(tr.result?.warehouses ?? []).filter((w) => w !== '未指定仓'), ...Object.keys(capacity)])).sort()
	);

	onMount(async () => {
		if (!tr.meta) noMeta = !(await loadMeta());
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

	function own(warehouse: string, on: boolean) {
		const next = { ...capacity };
		if (on) next[warehouse] = [...(current.default_capacity as number[])];
		else delete next[warehouse];
		current.capacity = next;
	}

	function changed(f: SettingField): boolean {
		return JSON.stringify(current[f.name]) !== JSON.stringify(defaults[f.name]);
	}

	function shown(value: unknown): string {
		if (typeof value === 'boolean') return value ? '是' : '否';
		if (Array.isArray(value)) return value.join(' / ');
		if (value && typeof value === 'object') return Object.keys(value).length ? '有' : '无';
		return String(value);
	}
</script>

<svelte:head>
	<title>设置 — 海运在途</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}
{#if message}<div class="banner ok">{message}</div>{/if}
{#if noMeta && !tr.meta}
	<div class="banner error">读不到设置项，请刷新页面；如果刚更新过代码，请重启 ./pfa web。</div>
{/if}

{#snippet week(values: number[])}
	<div class="week">
		{#each WEEK as d, i}
			<label class="small">
				{d}
				<input class="input" type="number" min="0" max="50" bind:value={values[i]} />
			</label>
		{/each}
	</div>
{/snippet}

{#each tr.meta?.settings_groups ?? [] as g}
	<div class="card" style="margin-bottom:var(--space-3)">
		<div class="card-kicker">{g.group}</div>
		{#each g.fields as f}
			<div class="row">
				<label for={f.name} style="font-size:13px;padding-top:6px">
					{f.label}
					{#if changed(f)}<span class="tag tag-accent" style="margin-left:4px">已改</span>{/if}
				</label>
				<div>
					{#if current[f.name] === undefined}
						<span class="text-muted small">加载中…</span>
					{:else if f.kind === 'week'}
						{@render week(current[f.name] as number[])}
					{:else if f.kind === 'week_by_warehouse'}
						{#each known as wh}
							<div class="wh">
								<label class="small" style="min-width:150px">
									<input type="checkbox" checked={!!capacity[wh]} onchange={(e) => own(wh, e.currentTarget.checked)} />
									{wh}
								</label>
								{#if capacity[wh]}
									{@render week(capacity[wh])}
								{:else}
									<span class="text-muted small">用默认</span>
								{/if}
							</div>
						{:else}
							<span class="text-muted small">拉取数据后可按仓设置。</span>
						{/each}
					{:else if typeof defaults[f.name] === 'boolean'}
						<input id={f.name} type="checkbox" bind:checked={current[f.name] as boolean} />
					{:else if typeof defaults[f.name] === 'number'}
						<input id={f.name} class="input" type="number" style="width:110px" bind:value={current[f.name]} />
						<span class="small">{f.unit}</span>
					{:else}
						<input id={f.name} class="input" style="width:100%;max-width:460px" bind:value={current[f.name]} />
					{/if}
					<div class="text-muted small" style="margin-top:4px">
						{f.help}{#if f.kind !== 'week_by_warehouse'}（默认：{shown(defaults[f.name])}{f.kind === 'week' ? ' 柜' : ''}）{/if}
					</div>
				</div>
			</div>
		{/each}
	</div>
{/each}

<div style="display:flex;gap:var(--space-2);flex-wrap:wrap;margin-top:var(--space-3)">
	<button class="btn" disabled={!dirty} onclick={() => run(() => api.saveSettings(current), '已保存，页面已按新设置重算。')}>保存</button>
	<button class="btn btn-ghost" onclick={() => run(api.resetSettings, '已恢复默认。')}>恢复默认</button>
</div>
<p class="text-muted small">"只看这些仓"和卸柜能力、异常的设置保存后马上重算；"拉数时检查锁柜订单"和并发在下次拉取时生效。</p>

<style>
	.row {
		display: grid;
		grid-template-columns: minmax(160px, 220px) 1fr;
		gap: var(--space-3);
		align-items: start;
		padding: var(--space-2) 0;
		border-top: 1px solid var(--color-divider);
	}
	.week {
		display: flex;
		gap: 6px;
		flex-wrap: wrap;
	}
	.week label {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 2px;
	}
	.week input {
		width: 52px;
		text-align: center;
	}
	.wh {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		flex-wrap: wrap;
		padding: 4px 0;
	}
	@media (max-width: 640px) {
		.row {
			grid-template-columns: 1fr;
		}
	}
</style>
