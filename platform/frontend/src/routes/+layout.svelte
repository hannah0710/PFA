<script lang="ts">
	import '../app.css';
	import { page } from '$app/state';

	let { children } = $props();

	const tools: { href: string; label: string; external?: boolean }[] = [
		{ href: '/fulfillment', label: '履约建议' },
		{ href: '/restock', label: '补货建议' },
		{ href: '/transit', label: '海运在途' },
		{ href: '/pfacom', label: 'PFA.com 订单' }
	];
</script>

<div style="min-height:100vh;background:var(--color-bg);color:var(--color-text)">
	<header>
		<nav class="nav">
			<a href="/" class="nav-brand" style="opacity:1;color:var(--color-text)">
				PFA Tools
				<span style="color:var(--color-accent);font-family:var(--font-body);font-weight:400;font-size:13px;letter-spacing:0.04em;margin-left:8px;opacity:0.75">内部工具</span>
			</a>
			{#each tools as tool}
				<a
					href={tool.href}
					target={tool.external ? '_blank' : undefined}
					aria-current={!tool.external && page.url.pathname.startsWith(tool.href) ? 'page' : undefined}
				>{tool.label}</a>
			{/each}
		</nav>
	</header>
	<main style="max-width:1180px;margin:0 auto;padding:var(--space-6) var(--space-4) var(--space-8)">
		{@render children()}
	</main>
</div>
