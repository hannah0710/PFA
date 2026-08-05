from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "tracker.db"
IMAGES_DIR = BASE_DIR / "static" / "images"
XLSX_PATH = Path("/Users/hyang/documents/pfa/low_turnover/Brooklyn+Office+Low-moving+Stock+0729_updated.xlsx")

DATABASE_URL = f"sqlite+aiosqlite:///{DB_PATH}"

CORS_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:5174",
    "http://localhost:5175",
    "http://localhost:5176",
    "http://localhost:4173",
]
