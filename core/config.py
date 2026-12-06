"""Central configuration constants. Reads the bot token from .env."""

import os
from pathlib import Path

from dotenv import load_dotenv

# Absolute base: a Task Scheduler / pythonw launch inherits an arbitrary cwd.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
GITHUB_TOKEN: str = os.getenv("GITHUB_TOKEN", "")  # Optional token to raise GitHub API limits to 5000 req/h
SUBSCRIPTIONS_FILE: str = str(PROJECT_ROOT / "subscriptions.json")
CHECK_INTERVAL_SEC: int = 3600  # 1 hour between full check cycles
API_DELAY_SEC: float = 3.0  # Delay between GitHub API requests to respect rate limits

# Default release-translation language (free Google endpoint). Used for users
# who have not chosen a language in settings; auto-translate itself defaults to
# off per user and is toggled in the bot's settings menu.
TARGET_LANG: str = os.getenv("TARGET_LANG", "ru")

# Default interface language; each user can switch it in the settings menu.
DEFAULT_UI_LANG: str = "en"

# Pagination
REPOS_PER_PAGE: int = 10  # Number of repos per page in the list

# Logging
LOG_DIR: str = str(PROJECT_ROOT / "logs")
LOG_FILE: str = "bot.log"
LOG_MAX_BYTES: int = 5 * 1024 * 1024  # 5 MB
LOG_BACKUP_COUNT: int = 3  # Keep up to 3 rotated files

PROXY_URL: str = os.getenv("PROXY_URL", "")
ADMIN_USER_ID: int = int(os.getenv("ADMIN_USER_ID", "0"))  # 0 = disabled; admin receives API-failure alerts
