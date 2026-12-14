<script lang="ts">
	// A SKU's picture: a small thumbnail that opens the large one. Pictures
	// are res.pfa.com images; the size is chosen by the '!WxH' suffix.
	import { t } from '$lib/i18n.svelte';

	let { src = '', alt = '', size = 40 }: { src?: string; alt?: string; size?: number } = $props();
	let broken = $state(false);
</script>

{#if src && !broken}
	<a href="{src}!800x800" target="_blank" rel="noopener" title={t('点开看大图', 'Open the large picture')} onclick={(e) => e.stopPropagation()} class="thumb" style="width:{size}px;height:{size}px">
		<img src="{src}!200x200" {alt} loading="lazy" width={size} height={size} onerror={() => (broken = true)} />
	</a>
{:else}
	<span class="thumb empty" style="width:{size}px;height:{size}px" title={t('没有图片', 'No picture')}></span>
{/if}

<style>
	.thumb {
		display: inline-flex;
		flex: none;
		border: 1px solid var(--color-divider);
		border-radius: 4px;
		overflow: hidden;
		background: #fff;
		vertical-align: middle;
	}
	.thumb img {
		width: 100%;
		height: 100%;
		object-fit: contain;
	}
	.empty {
		background: var(--color-divider);
		opacity: 0.4;
	}
</style>
