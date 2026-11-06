<svelte:head>
	<title>PFA Tools</title>
</svelte:head>

<div class="page-head">
	<div>
		<h1>PFA Tools</h1>
		<p class="text-muted" style="margin:0">仓库和运营用的内部工具。所有结果都是建议，仅供参考。</p>
	</div>
</div>

<div class="grid-cards" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr))">
	<a class="card elev-sm" href="/fulfillment">
		<div class="card-kicker">仓库</div>
		<div class="card-title" style="font-size:24px">订单履约建议</div>
		<p class="card-body">现货马上能发的订单；提哪些已到柜就能整单发；提柜顺序。</p>
	</a>
	<a class="card elev-sm" href="/restock">
		<div class="card-kicker">电商</div>
		<div class="card-title" style="font-size:24px">补货建议</div>
		<p class="card-body">锁货、转电商仓、锁定库存释放、异地调拨，外部 adhoc 需求合并。</p>
	</a>
	<a class="card elev-sm" href="/transit">
		<div class="card-kicker">物流</div>
		<div class="card-title" style="font-size:24px">海运在途监控</div>
		<p class="card-body">海上有哪些柜、哪天到、柜里有什么；每天到柜和卸柜压力；逾期、卡住、影响订单的异常。</p>
	</a>
	<a class="card elev-sm" href="/pfacom">
		<div class="card-kicker">PFA.com</div>
		<div class="card-title" style="font-size:24px">订单看板</div>
		<p class="card-body">每天多少单、客户自助还是销售录入、完成率、复购、发货时效、待发货和待付款。</p>
	</a>
	<div class="card" style="opacity:0.55">
		<div class="card-kicker">规划中</div>
		<div class="card-title" style="font-size:24px">生产单</div>
		<p class="card-body">以后加在这里。</p>
	</div>
</div>
