import logging
from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import CORS_ORIGINS, IMAGES_DIR
from app.database import async_session, init_db
from app.routers import products, snapshots, metrics
from app.services.snapshot_service import import_from_warehouse_api

logger = logging.getLogger("app.scheduler")
scheduler = AsyncIOScheduler()


async def _scheduled_warehouse_refresh():
    async with async_session() as session:
        try:
            result = await import_from_warehouse_api(session)
            logger.info("Scheduled warehouse refresh: %s", result)
        except Exception:
            logger.exception("Scheduled warehouse refresh failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    # Daily inventory refresh — 08:00 US Pacific time (handles PST/PDT automatically).
    scheduler.add_job(
        _scheduled_warehouse_refresh,
        CronTrigger(hour=8, minute=0, timezone=ZoneInfo("America/Los_Angeles")),
        id="daily_warehouse_refresh",
        misfire_grace_time=3600,
    )
    scheduler.start()
    yield
    scheduler.shutdown()


app = FastAPI(
    title="Low-Turnover Stock Tracker",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(products.router)
app.include_router(snapshots.router)
app.include_router(metrics.router)

# Serve product images
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(IMAGES_DIR.parent)), name="static")


@app.get("/api/health")
async def health():
    return {"status": "ok"}
