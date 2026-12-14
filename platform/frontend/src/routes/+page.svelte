<script lang="ts">
	import { t } from '$lib/i18n.svelte';
</script>

<svelte:head>
	<title>PFA Tools</title>
</svelte:head>

<div class="page-head">
	<div>
		<h1>PFA Tools</h1>
		<p class="text-muted" style="margin:0">{t('仓库和运营用的内部工具。所有结果都是建议，仅供参考。', 'Internal tools for the warehouse and operations. Every result is a suggestion, for reference only.')}</p>
	</div>
</div>

<div class="grid-cards" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr))">
	<a class="card elev-sm" href="/fulfillment">
		<div class="card-kicker">{t('仓库', 'Warehouse')}</div>
		<div class="card-title" style="font-size:24px">{t('订单履约建议', 'Order fulfillment')}</div>
		<p class="card-body">{t('现货马上能发的订单；提哪些已到柜就能整单发；提柜顺序。', 'Orders that can ship from stock now; which arrived containers to pick up to complete whole orders; pickup order.')}</p>
	</a>
	<a class="card elev-sm" href="/restock">
		<div class="card-kicker">{t('电商', 'E-commerce')}</div>
		<div class="card-title" style="font-size:24px">{t('补货建议', 'Restock')}</div>
		<p class="card-body">{t('锁货、转电商仓、锁定库存释放、异地调拨，外部 adhoc 需求合并。', 'Lock stock, transfer to e-com, release locks, cross-region transfers, with ad-hoc external requests merged in.')}</p>
	</a>
	<a class="card elev-sm" href="/transit">
		<div class="card-kicker">{t('物流', 'Logistics')}</div>
		<div class="card-title" style="font-size:24px">{t('海运在途监控', 'Ocean transit monitor')}</div>
		<p class="card-body">{t('海上有哪些柜、哪天到、柜里有什么；每天到柜和卸柜压力；逾期、卡住、影响订单的异常。', 'Which containers are at sea, when they arrive and what is in them; daily arrivals and unloading load; overdue, stuck and order-blocking exceptions.')}</p>
	</a>
	<a class="card elev-sm" href="/pfacom">
		<div class="card-kicker">PFA.com</div>
		<div class="card-title" style="font-size:24px">{t('订单看板', 'Order dashboard')}</div>
		<p class="card-body">{t('每天多少单、客户自助还是销售录入、完成率、复购、发货时效、待发货和待付款。', 'Orders per day, self-serve vs. sales-entered, completion rate, repeat buying, shipping time, orders waiting to ship or to be paid.')}</p>
	</a>
	<a class="card elev-sm" href="/temu_management">
		<div class="card-kicker">Temu</div>
		<div class="card-title" style="font-size:24px">{t('Temu 管理', 'Temu management')}</div>
		<p class="card-body">{t('Temu SKU 在 NJ / CA 各仓的电商、批发现货和在途，补货和调拨建议；listing 尺寸、重量、在售状态。', 'Retail and wholesale stock, on hand and incoming, of the Temu SKUs at each NJ / CA warehouse, with replenishment and transfer suggestions; listing size, weight and live status.')}</p>
	</a>
	<div class="card" style="opacity:0.55">
		<div class="card-kicker">{t('规划中', 'Planned')}</div>
		<div class="card-title" style="font-size:24px">{t('生产单', 'Production orders')}</div>
		<p class="card-body">{t('以后加在这里。', 'Coming here later.')}</p>
	</div>
</div>
