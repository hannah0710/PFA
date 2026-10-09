<script lang="ts">
	import { onMount } from 'svelte';
	import { restockApi, type Settings, type SettingsResponse, type TrialRow } from '$lib/api/restock';
	import { currentDay, changed, fmt } from '$lib/restock/state.svelte';

	let s = $state<SettingsResponse | null>(null);
	let draft = $state<Settings>({});
	let errors = $state<string[]>([]);
	let message = $state('');
	let trial = $state<{ day: string; rows: TrialRow[] } | null>(null);
	let busy = $state(false);

	onMount(async () => {
		s = await restockApi.settings();
		draft = { ...s.current };
	});

	function differs(value: unknown, dflt: unknown): boolean {
		const a = Number(value);
		const b = Number(dflt);
		if (!Number.isNaN(a) && !Number.isNaN(b) && String(value).trim() !== '') return a !== b;
		return String(value).trim() !== String(dflt).trim();
	}

	async function act(fn: () => Promise<void>) {
		busy = true;
		errors = [];
		message = '';
		try {
			await fn();
		} catch (e) {
			const msg = e instanceof Error ? e.message : String(e);
			errors = msg.split('；');
		} finally {
			busy = false;
		}
	}

	const tryIt = () => act(async () => { trial = await restockApi.trial(draft, currentDay()); });
	const save = () =>
		act(async () => {
			s = await restockApi.saveSettings(draft, currentDay());
			draft = { ...s.current };
			trial = null;
			message = '已保存，并应用到当前查看的这一天。';
			changed();
		});
	const reset = () =>
		act(async () => {
			if (!confirm('所有参数恢复默认值？')) return;
			s = await restockApi.resetSettings(currentDay());
			draft = { ...s.current };
			trial = null;
			message = '已全部恢复默认。';
			changed();
		});
</script>

<svelte:head>
	<title>参数设置 — 补货建议</title>
</svelte:head>

<h2 style="font-size:22px;margin:0 0 4px">参数设置</h2>
<p class="text-muted small" style="margin:0 0 var(--space-3)">
	默认值就是规则最初定的值。改完先「试算」看影响（用 {currentDay() ?? '最新'} 的数据），满意再「保存并应用」。改过的参数会高亮。
</p>

{#if errors.length}
	<div class="banner error"><b>参数有误：</b>{errors.join('；')}</div>
{/if}
{#if message}<div class="banner ok">{message}</div>{/if}

{#if trial}
	<div class="card" style="margin-bottom:var(--space-4)">
		<div class="card-kicker">试算结果（还没保存） · 左边是当前参数，右边是新参数</div>
		<div class="table-wrap">
			<table class="table" style="min-width:720px">
				<thead><tr><th>操作</th><th class="num">条数</th><th class="num">件数</th><th>新增的商品</th><th>不再出现的商品</th></tr></thead>
				<tbody>
					{#each trial.rows as row}
						<tr style="vertical-align:top">
							<td class="nowrap">{row.label}</td>
							<td class="num">{row.count[0]} → <b class:up={row.count[1] > row.count[0]} class:down={row.count[1] < row.count[0]}>{row.count[1]}</b></td>
							<td class="num">{fmt(row.pcs[0])} → <b>{fmt(row.pcs[1])}</b></td>
							<td class="small">{row.added.join('、')}</td>
							<td class="small">{row.removed.join('、')}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	</div>
{/if}

{#if s}
	{#each s.groups as g}
		<div class="card" style="margin-bottom:var(--space-3)">
			<div class="card-kicker">{g.group}</div>
			{#each g.fields as f}
				<div
					style="display:grid;grid-template-columns:minmax(160px,260px) 1fr;gap:var(--space-3);align-items:start;padding:var(--space-2) 0;border-top:1px solid var(--color-divider)"
					style:background={differs(draft[f.name], s.defaults[f.name]) ? 'var(--color-accent-100)' : undefined}
				>
					<label for={f.name} style="font-size:13px;padding-top:6px">
						<b>{f.label}</b>{#if f.unit} <span class="text-muted">（{f.unit}）</span>{/if}
					</label>
					<div>
						{#if typeof s.defaults[f.name] === 'string'}
							<input id={f.name} class="input" style="width:100%;max-width:420px" bind:value={draft[f.name]} />
						{:else}
							<input id={f.name} class="input" type="number" step="any" style="width:120px" bind:value={draft[f.name]} />
						{/if}
						<div class="text-muted small" style="margin-top:4px">{f.help} 默认 {s.defaults[f.name]}</div>
					</div>
				</div>
			{/each}
		</div>
	{/each}

	<div class="card" style="margin-bottom:var(--space-3)">
		<div class="card-kicker">名单与映射（只读）</div>
		{#each s.lists as [k, v]}
			<div style="display:grid;grid-template-columns:minmax(160px,260px) 1fr;gap:var(--space-3);padding:var(--space-2) 0;border-top:1px solid var(--color-divider);font-size:13px">
				<b>{k}</b><span>{v}</span>
			</div>
		{/each}
	</div>

	<div style="display:flex;gap:var(--space-2);flex-wrap:wrap">
		<button class="btn" disabled={busy} onclick={tryIt}>试算</button>
		<button class="btn" disabled={busy} onclick={save}>保存并应用</button>
		<button class="btn btn-ghost" disabled={busy} onclick={reset}>全部恢复默认</button>
	</div>
{/if}
