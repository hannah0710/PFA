<script lang="ts">
	import { restockApi, type Settings, type SettingsResponse, type TrialRow } from '$lib/api/restock';
	import { rs, currentDay, changed, fmt } from '$lib/restock/state.svelte';
	import { t } from '$lib/i18n.svelte';

	let s = $state<SettingsResponse | null>(null);
	let draft = $state<Settings>({});
	let errors = $state<string[]>([]);
	let message = $state('');
	let trial = $state<{ day: string; rows: TrialRow[] } | null>(null);
	let busy = $state(false);

	// Again when the language changes: the labels and help come from the backend.
	$effect(() => {
		rs.version;
		restockApi.settings().then((x) => {
			if (!s) draft = { ...x.current };
			s = x;
		});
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
			message = t('已保存，并应用到当前查看的这一天。', 'Saved, and applied to the day being viewed.');
			changed();
		});
	const reset = () =>
		act(async () => {
			if (!confirm(t('所有参数恢复默认值？', 'Restore every setting to its default?'))) return;
			s = await restockApi.resetSettings(currentDay());
			draft = { ...s.current };
			trial = null;
			message = t('已全部恢复默认。', 'All defaults restored.');
			changed();
		});
</script>

<svelte:head>
	<title>{t('参数设置 — 补货建议', 'Settings — Restock')}</title>
</svelte:head>

<h2 style="font-size:22px;margin:0 0 4px">{t('参数设置', 'Settings')}</h2>
<p class="text-muted small" style="margin:0 0 var(--space-3)">
	{t(
		`默认值就是规则最初定的值。改完先「试算」看影响（用 ${currentDay() ?? '最新'} 的数据），满意再「保存并应用」。改过的参数会高亮。`,
		`The defaults are the values the rules were written with. After a change, "Try it" first to see the effect (on ${currentDay() ?? 'the latest'} data), then "Save and apply". Changed settings are highlighted.`
	)}
</p>

{#if errors.length}
	<div class="banner error"><b>{t('参数有误：', 'Invalid settings: ')}</b>{errors.join(t('；', '; '))}</div>
{/if}
{#if message}<div class="banner ok">{message}</div>{/if}

{#if trial}
	<div class="card" style="margin-bottom:var(--space-4)">
		<div class="card-kicker">{t('试算结果（还没保存） · 左边是当前参数，右边是新参数', 'Trial (not saved) · current settings on the left, new on the right')}</div>
		<div class="table-wrap">
			<table class="table" style="min-width:720px">
				<thead><tr><th>{t('操作', 'Operation')}</th><th class="num">{t('条数', 'Rows')}</th><th class="num">{t('件数', 'Pieces')}</th><th>{t('新增的商品', 'Products added')}</th><th>{t('不再出现的商品', 'Products dropped')}</th></tr></thead>
				<tbody>
					{#each trial.rows as row}
						<tr style="vertical-align:top">
							<td class="nowrap">{row.label}</td>
							<td class="num">{row.count[0]} → <b class:up={row.count[1] > row.count[0]} class:down={row.count[1] < row.count[0]}>{row.count[1]}</b></td>
							<td class="num">{fmt(row.pcs[0])} → <b>{fmt(row.pcs[1])}</b></td>
							<td class="small">{row.added.join(t('、', ', '))}</td>
							<td class="small">{row.removed.join(t('、', ', '))}</td>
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
						<b>{f.label}</b>{#if f.unit} <span class="text-muted">{t(`（${f.unit}）`, `(${f.unit})`)}</span>{/if}
					</label>
					<div>
						{#if typeof s.defaults[f.name] === 'string'}
							<input id={f.name} class="input" style="width:100%;max-width:420px" bind:value={draft[f.name]} />
						{:else}
							<input id={f.name} class="input" type="number" step="any" style="width:120px" bind:value={draft[f.name]} />
						{/if}
						<div class="text-muted small" style="margin-top:4px">{f.help} {t('默认', 'Default')} {s.defaults[f.name]}</div>
					</div>
				</div>
			{/each}
		</div>
	{/each}

	<div class="card" style="margin-bottom:var(--space-3)">
		<div class="card-kicker">{t('名单与映射（只读）', 'Lists and mappings (read-only)')}</div>
		{#each s.lists as [k, v]}
			<div style="display:grid;grid-template-columns:minmax(160px,260px) 1fr;gap:var(--space-3);padding:var(--space-2) 0;border-top:1px solid var(--color-divider);font-size:13px">
				<b>{k}</b><span>{v}</span>
			</div>
		{/each}
	</div>

	<div style="display:flex;gap:var(--space-2);flex-wrap:wrap">
		<button class="btn" disabled={busy} onclick={tryIt}>{t('试算', 'Try it')}</button>
		<button class="btn" disabled={busy} onclick={save}>{t('保存并应用', 'Save and apply')}</button>
		<button class="btn btn-ghost" disabled={busy} onclick={reset}>{t('全部恢复默认', 'Restore all defaults')}</button>
	</div>
{/if}
