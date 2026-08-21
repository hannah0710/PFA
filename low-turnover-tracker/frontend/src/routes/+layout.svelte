<script lang="ts">
	import '../app.css';
	import { page } from '$app/state';
	import { base } from '$app/paths';
	import { t } from '$lib/i18n.svelte';
	import LanguageSwitcher from '../components/LanguageSwitcher.svelte';
	let { children } = $props();
</script>

<div style="min-height:100vh;background:var(--color-bg);color:var(--color-text)">
	<div style="padding:6px var(--space-4);border-bottom:1px solid var(--color-divider)">
		<LanguageSwitcher />
	</div>
	<header style="border-bottom:1px solid var(--color-divider)">
		<div class="nav">
			<span class="nav-brand">
				United Scents
				<span style="color:var(--color-accent);font-family:var(--font-body);font-weight:400;font-size:13px;letter-spacing:0.04em;margin-left:8px;opacity:0.75">{t('app_subtitle')}</span>
			</span>
			<a href="{base}/" aria-current={page.url.pathname === base + '/' ? 'page' : undefined}>{t('nav_dashboard')}</a>
			<a href="{base}/products" aria-current={page.url.pathname.startsWith(base + '/products') ? 'page' : undefined}>{t('nav_products')}</a>
		</div>
	</header>
	<main style="max-width:1180px;margin:0 auto;padding:var(--space-6) var(--space-4) var(--space-8)">
		{@render children()}
	</main>
</div>
