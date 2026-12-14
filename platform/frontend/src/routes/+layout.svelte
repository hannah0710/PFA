<script lang="ts">
	import '../app.css';
	import { page } from '$app/state';
	import { i18n, locale, setLang, t } from '$lib/i18n.svelte';

	let { children } = $props();

	let tools = $derived<{ href: string; label: string; external?: boolean }[]>([
		{ href: '/fulfillment', label: t('履约建议', 'Fulfillment') },
		{ href: '/restock', label: t('补货建议', 'Restock') },
		{ href: '/transit', label: t('海运在途', 'Ocean transit') },
		{ href: '/pfacom', label: t('PFA.com 订单', 'PFA.com orders') },
		{ href: '/temu_management', label: t('Temu 管理', 'Temu') }
	]);

	$effect(() => {
		document.documentElement.lang = locale();
	});
</script>

<div style="min-height:100vh;background:var(--color-bg);color:var(--color-text)">
	<header>
		<nav class="nav">
			<a href="/" class="nav-brand" style="opacity:1;color:var(--color-text)">
				PFA Tools
				<span style="color:var(--color-accent);font-family:var(--font-body);font-weight:400;font-size:13px;letter-spacing:0.04em;margin-left:8px;opacity:0.75">{t('内部工具', 'Internal')}</span>
			</a>
			{#each tools as tool}
				<a
					href={tool.href}
					target={tool.external ? '_blank' : undefined}
					aria-current={!tool.external && page.url.pathname.startsWith(tool.href) ? 'page' : undefined}
				>{tool.label}</a>
			{/each}
			<span class="seg lang" role="radiogroup" aria-label={t('语言', 'Language')}>
				<label class="seg-opt">
					<input type="radio" name="lang" checked={i18n.lang === 'zh'} onchange={() => setLang('zh')} />中文
				</label>
				<label class="seg-opt">
					<input type="radio" name="lang" checked={i18n.lang === 'en'} onchange={() => setLang('en')} />EN
				</label>
			</span>
		</nav>
	</header>
	<main style="max-width:1180px;margin:0 auto;padding:var(--space-6) var(--space-4) var(--space-8)">
		{@render children()}
	</main>
</div>

<style>
	.lang .seg-opt {
		padding: 3px 10px;
		font-size: 12px;
	}
</style>
