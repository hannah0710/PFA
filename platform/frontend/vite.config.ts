import adapter from '@sveltejs/adapter-static';
import { sveltekit } from '@sveltejs/kit/vite';
import tailwindcss from '@tailwindcss/vite';
import { defineConfig } from 'vite';

export default defineConfig({
	plugins: [
		tailwindcss(),
		sveltekit({
			compilerOptions: {
				runes: ({ filename }) =>
					filename.split(/[/\\]/).includes('node_modules') ? undefined : true
			},
			// Every page loads its data in the browser, so this builds to a plain
			// static SPA the backend (./pfa web) serves next to /api.
			adapter: adapter({ fallback: 'index.html' })
		})
	],
	server: {
		// ./pfa dev: the API runs on :8770 with reload.
		proxy: { '/api': 'http://127.0.0.1:8770' }
	}
});
