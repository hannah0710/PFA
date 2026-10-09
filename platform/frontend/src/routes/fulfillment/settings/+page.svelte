<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Settings } from '$lib/api/fulfillment';
	import { ff, load } from '$lib/fulfillment/state.svelte';

	let current = $state<Settings>({});
	let defaults = $state<Settings>({});
	let saved = $state<Settings>({});
	let message = $state('');
	let error = $state('');
	let trial = $state<null | { trial: Record<string, unknown>; saved: Record<string, unknown> }>(null);

	let dirty = $derived(JSON.stringify(current) !== JSON.stringify(saved));

	onMount(async () => {
		const s = await api.settings();
		current = { ...s.current };
		saved = { ...s.current };
		defaults = s.defaults;
	});

	async function run(action: () => Promise<{ current: Settings; defaults: Settings }>, done: string) {
		error = message = '';
		try {
			const s = await action();
			current = { ...s.current };
			saved = { ...s.current };
			message = done;
			trial = null;
			ff.window = null;
			ff.sort = null;
			await load();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	async function tryIt() {
		error = message = '';
		try {
			trial = await api.trial(current, ff.result?.run.id);
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	function shown(f: { choices?: Record<string, string> }, value: unknown): string {
		if (typeof value === 'boolean') return value ? '是' : '否';
		if (f.choices && typeof value === 'string') return f.choices[value] ?? value;
		return String(value);
	}

	const compare = [
		['A', 'A 现货已锁足'],
		['B', 'B 补锁后可发'],
		['C', 'C 等柜'],
		['ready', '提柜后可整单'],
		['containers', '要提的柜'],
		['orders', '范围内订单']
	];
</script>

<svelte:head>
	<title>设置 — 履约建议</title>
</svelte:head>

{#if error}<div class="banner error">{error}</div>{/if}
{#if message}<div class="banner ok">{message}</div>{/if}

{#each ff.meta?.settings_groups ?? [] as g}
	<div class="card" style="margin-bottom:var(--space-3)">
		<div class="card-kicker">{g.group}</div>
		{#each g.fields as f}
			<div style="display:grid;grid-template-columns:minmax(160px,220px) 1fr;gap:var(--space-3);align-items:start;padding:var(--space-2) 0;border-top:1px solid var(--color-divider)">
				<label for={f.name} style="font-size:13px;padding-top:6px">
					{f.label}
					{#if current[f.name] !== defaults[f.name]}<span class="tag tag-accent" style="margin-left:4px">已改</span>{/if}
				</label>
				<div>
					{#if typeof defaults[f.name] === 'boolean'}
						<input id={f.name} type="checkbox" bind:checked={current[f.name] as boolean} />
					{:else if f.choices}
						<select id={f.name} class="input" bind:value={current[f.name]}>
							{#each Object.entries(f.choices) as [v, label]}<option value={v}>{label}</option>{/each}
						</select>
					{:else if typeof defaults[f.name] === 'number'}
						<input id={f.name} class="input" type="number" style="width:110px" bind:value={current[f.name]} />
						<span class="small">{f.unit}</span>
					{:else}
						<input id={f.name} class="input" style="width:100%;max-width:460px" bind:value={current[f.name]} />
					{/if}
					<div class="text-muted small" style="margin-top:4px">{f.help}（默认：{shown(f, defaults[f.name])}）</div>
				</div>
			</div>
		{/each}
	</div>
{/each}

<div style="display:flex;gap:var(--space-2);flex-wrap:wrap;margin-top:var(--space-3)">
	<button class="btn" disabled={!dirty || !ff.result} onclick={tryIt}>试算</button>
	<button class="btn" disabled={!dirty} onclick={() => run(() => api.saveSettings(current), '已保存，页面已按新设置重算。')}>保存</button>
	<button class="btn btn-ghost" onclick={() => run(api.resetSettings, '已恢复默认。')}>恢复默认</button>
</div>

{#if trial}
	<div class="card" style="margin-top:var(--space-4)">
		<div class="card-kicker">试算（未保存）</div>
		<table class="table">
			<thead><tr><th></th><th class="num">现在</th><th class="num">试算</th></tr></thead>
			<tbody>
				{#each compare as [k, label]}
					<tr>
						<td>{label}</td>
						<td class="num">{String(trial.saved[k])}</td>
						<td class="num" style:font-weight={trial.saved[k] !== trial.trial[k] ? 600 : 400}>{String(trial.trial[k])}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{/if}
