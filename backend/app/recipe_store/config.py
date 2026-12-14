"""Settings for the local recipe store (SQLite). Everything has a working default."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_DIR / ".env", override=False)   # also works when the MCP server is started on its own

STORE_DIR = Path(os.getenv("MEAF_RECIPE_STORE_DIR", str(BACKEND_DIR / "data" / "recipes"))).expanduser().resolve()
DB_PATH = STORE_DIR / "recipes.db"

# Optional. Without a token GitHub allows ~60 requests/hour; with one, 5000.
GITHUB_TOKEN = os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN", "")
GITHUB_TIMEOUT_SECONDS = int(os.getenv("MEAF_GITHUB_TIMEOUT", "20"))


def store_dir() -> Path:
    raw = os.getenv("MEAF_RECIPE_STORE_DIR")
    return Path(raw).expanduser().resolve() if raw else STORE_DIR


def db_path() -> Path:
    return store_dir() / "recipes.db"


def github_token() -> str:
    return os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN", "").strip() or GITHUB_TOKEN


# ---------------------------------------------------------------------------
# Scheduled GitHub sync  (change these whenever you want)
# ---------------------------------------------------------------------------
# How often the sync job runs, in HOURS.  48 = once every 2 days.
# Override without touching code:  MEAF_SYNC_INTERVAL_HOURS=24  in backend/.env
# Set to 0 to switch the scheduler off.  Fractions work for testing (0.01 = 36 s).
SYNC_INTERVAL_HOURS = float(os.getenv("MEAF_SYNC_INTERVAL_HOURS", "48"))

# True  -> also run one sync right after the app starts if it has never run before.
# False -> the first run happens SYNC_INTERVAL_HOURS after the first start.
SYNC_RUN_ON_STARTUP = os.getenv("MEAF_SYNC_RUN_ON_STARTUP", "false").lower() in ("1", "true", "yes")

# True -> also compare the file's last-commit date (1 extra API call per file).
# False -> compare only the blob sha.
SYNC_CHECK_COMMIT_DATE = os.getenv("MEAF_SYNC_CHECK_COMMIT_DATE", "true").lower() in ("1", "true", "yes")
