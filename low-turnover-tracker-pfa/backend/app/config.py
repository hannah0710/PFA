import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DB_PATH = BASE_DIR / "data" / "tracker.db"
IMAGES_DIR = BASE_DIR / "static" / "images"
XLSX_PATH = BASE_DIR / "data" / "source.xlsx"

DATABASE_URL = f"sqlite+aiosqlite:///{DB_PATH}"

CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://localhost:5175",
    "http://localhost:4173",
    # Production: the SPA is served same-origin behind nginx (which reverse-proxies
    # /pfa-sales-monitor/api -> this app), so CORS isn't strictly needed there, but
    # keep the origin allow-listed for any direct browser calls.
    "https://us.pfaworld.com",
]

# Warehouse APIs — one yunshu-api token for both. See the plan's "Context" section.
WAREHOUSE_INVENTORY_URL = os.environ.get(
    "WAREHOUSE_INVENTORY_URL", "https://bizserv.pfa.com/api/warehouse/inventory"
)
WAREHOUSE_COST_URL = os.environ.get(
    "WAREHOUSE_COST_URL", "https://bizserv.pfa.com/api/warehouse/cost"
)
WAREHOUSE_API_AUTH = os.environ.get("WAREHOUSE_API_AUTH")

# Dashboard value-reduction goal. Target 0 == "not set yet" -> gauge renders 0%.
GOAL_TARGET_VALUE = float(os.environ.get("GOAL_TARGET_VALUE", "0") or 0)
GOAL_DEADLINE = os.environ.get("GOAL_DEADLINE", "2026-12-31")
