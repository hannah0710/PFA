<script lang="ts">
	import { i18n } from '$lib/i18n.svelte';
</script>

<div style="display:inline-flex;gap:2px;font-size:12px" role="radiogroup" aria-label="Language">
	<button
		type="button"
		class="btn"
		style="padding:2px 10px;font-weight:{i18n.locale === 'en' ? 600 : 400};opacity:{i18n.locale === 'en' ? 1 : 0.55}"
		aria-pressed={i18n.locale === 'en'}
		onclick={() => i18n.set('en')}
	>
		EN
	</button>
	<button
		type="button"
		class="btn"
		style="padding:2px 10px;font-weight:{i18n.locale === 'zh' ? 600 : 400};opacity:{i18n.locale === 'zh' ? 1 : 0.55}"
		aria-pressed={i18n.locale === 'zh'}
		onclick={() => i18n.set('zh')}
	>
		中文
	</button>
</div>
