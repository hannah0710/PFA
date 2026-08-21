import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig(({ command }) => ({
	plugins: [
		tailwindcss(),
		sveltekit({
			compilerOptions: {
				// Force runes mode for the project, except for libraries. Can be removed in svelte 6.
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},

			// Every page fetches its data client-side (no server load functions), so this
			// builds to a plain static SPA that Nginx can serve directly — no Node process
			// needed in production. fallback:'index.html' handles dynamic routes like
			// /products/[sku] that can't be known at build time.
			adapter: adapter({ fallback: 'index.html' }),

			// Production is served from https://us.pfaworld.com/perfume-sales-monitor, not
			// the domain root — but keep local dev at '/' so `npm run dev` stays convenient.
			paths: { base: command === 'build' ? '/perfume-sales-monitor' : '' }
		})
	]
}));
