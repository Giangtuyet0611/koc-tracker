import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
STATIC_DIR = BASE_DIR / "static"
DB_PATH = DATA_DIR / "koc_tracker.db"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

APIFY_TOKEN = os.getenv("APIFY_TOKEN", "").strip()
APIFY_TIKTOK_ACTOR = os.getenv("APIFY_TIKTOK_ACTOR", "clockworks~tiktok-scraper").strip()
APIFY_INSTAGRAM_ACTOR = os.getenv("APIFY_INSTAGRAM_ACTOR", "apify~instagram-scraper").strip()
APIFY_FACEBOOK_ACTOR = os.getenv("APIFY_FACEBOOK_ACTOR", "apify~facebook-posts-scraper").strip()

AUTO_SYNC_INTERVAL_HOURS = float(os.getenv("AUTO_SYNC_INTERVAL_HOURS", "6"))
PORT = int(os.getenv("PORT", "8000"))
