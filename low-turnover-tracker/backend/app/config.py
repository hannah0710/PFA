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
    "http://localhost:5176",
    "http://localhost:4173",
    "https://us.pfaworld.com",
]

# Warehouse inventory API — see IMPLEMENTATION_PLAN.md "Warehouse API Integration"
WAREHOUSE_API_URL = os.environ.get("WAREHOUSE_API_URL", "https://bizserv.pfa.com/api/warehouse/inventory")
WAREHOUSE_API_AUTH = os.environ.get("WAREHOUSE_API_AUTH")
