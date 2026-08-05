<script lang="ts">
	import '../app.css';
	import { page } from '$app/state';
	let { children } = $props();
</script>

<div style="min-height:100vh;background:var(--color-bg);color:var(--color-text)">
	<header style="border-bottom:1px solid var(--color-divider)">
		<div class="nav">
			<span class="nav-brand">
				United Scents
				<span style="color:var(--color-accent);font-family:var(--font-body);font-weight:400;font-size:13px;letter-spacing:0.04em;margin-left:8px;opacity:0.75">Low-Turnover Tracker</span>
			</span>
			<a href="/" aria-current={page.url.pathname === '/' ? 'page' : undefined}>Dashboard</a>
			<a href="/products" aria-current={page.url.pathname.startsWith('/products') ? 'page' : undefined}>Products</a>
		</div>
	</header>
	<main style="max-width:1180px;margin:0 auto;padding:var(--space-6) var(--space-4) var(--space-8)">
		{@render children()}
	</main>
</div>
