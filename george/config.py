"""
Centralised configuration loaded from .env.
All other modules import from here — never call os.getenv() elsewhere.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env relative to this file so the script works from any cwd
_env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=_env_path)

# ---- Canvas ----------------------------------------------------------------
CANVAS_BASE_URL: str = os.getenv("CANVAS_BASE_URL", "").rstrip("/")
CANVAS_API_TOKEN: str = os.getenv("CANVAS_API_TOKEN", "")

# ---- Blackboard ------------------------------------------------------------
BLACKBOARD_URL: str = os.getenv("BLACKBOARD_URL", "").rstrip("/")
BLACKBOARD_USERNAME: str = os.getenv("BLACKBOARD_USERNAME", "")
BLACKBOARD_PASSWORD: str = os.getenv("BLACKBOARD_PASSWORD", "")
BLACKBOARD_COOKIES_FILE: str = os.getenv("BLACKBOARD_COOKIES_FILE", "george_bb_session.json")
BLACKBOARD_HEADLESS: bool = os.getenv("BLACKBOARD_HEADLESS", "false").lower() == "true"

# ---- Google ----------------------------------------------------------------
GOOGLE_CREDENTIALS_FILE: str = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")
GOOGLE_TOKEN_FILE: str = os.getenv("GOOGLE_TOKEN_FILE", "token.json")
GOOGLE_CALENDAR_IDS: list = [
    cid.strip() for cid in os.getenv("GOOGLE_CALENDAR_IDS", "primary").split(",")
]
GMAIL_SEARCH_QUERY: str = os.getenv(
    "GMAIL_SEARCH_QUERY",
    "from:(canvas OR blackboard OR ashland.edu OR northcentralstate.edu) newer_than:7d",
)

# ---- Claude ----------------------------------------------------------------
ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL: str = os.getenv("CLAUDE_MODEL", "claude-opus-4-8")
CLAUDE_MAX_TOKENS: int = int(os.getenv("CLAUDE_MAX_TOKENS", "4096"))

# ---- Telegram --------------------------------------------------------------
TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "")

# ---- General ---------------------------------------------------------------
LOOKAHEAD_DAYS: int = int(os.getenv("LOOKAHEAD_DAYS", "7"))
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()

_base = Path(__file__).parent
BRIEFINGS_DIR: Path = _base / os.getenv("BRIEFINGS_DIR", "briefings")
LOGS_DIR: Path = _base / os.getenv("LOGS_DIR", "logs")

# Create output directories if they don't exist
BRIEFINGS_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)


def validate() -> list[str]:
    """Return a list of missing/invalid config keys so main.py can warn early."""
    errors = []
    if not CANVAS_BASE_URL:
        errors.append("CANVAS_BASE_URL is not set")
    if not CANVAS_API_TOKEN:
        errors.append("CANVAS_API_TOKEN is not set")
    if not BLACKBOARD_URL:
        errors.append("BLACKBOARD_URL is not set")
    if not ANTHROPIC_API_KEY:
        errors.append("ANTHROPIC_API_KEY is not set")
    if not TELEGRAM_BOT_TOKEN:
        errors.append("TELEGRAM_BOT_TOKEN is not set")
    if not TELEGRAM_CHAT_ID:
        errors.append("TELEGRAM_CHAT_ID is not set")
    return errors
