"""
George — Personal Academic Assistant
Entry point: orchestrates all scrapers, integrations, and the AI briefing.

Usage:
    python main.py                  # Run once immediately
    python main.py --schedule       # Start the daily 8 AM scheduler
    python main.py --setup-blackboard  # Interactive first-time Blackboard login
    python main.py --test-telegram  # Verify Telegram connectivity
    python main.py --dashboard      # Start the local web dashboard only
"""

import argparse
import logging
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

import schedule
import time

# Internal imports
import config
from logger import setup_logging
from scrapers.canvas import CanvasScraper
from scrapers.blackboard import BlackboardScraper
from integrations.google_calendar import GoogleCalendarIntegration
from integrations.gmail import GmailIntegration
from integrations.telegram_bot import TelegramBot
from agent.prioritizer import Prioritizer
from agent.briefing import BriefingGenerator

logger = logging.getLogger("george")


# ============================================================================
# Core run function
# ============================================================================

def run_george() -> int:
    """
    Execute a complete George cycle:
      1. Scrape all data sources (errors are caught per-source)
      2. Prioritise and build a snapshot
      3. Generate AI briefing
      4. Save to markdown file
      5. Send to Telegram

    Returns 0 on success, 1 if the briefing could not be delivered.
    """
    start_time = datetime.now(timezone.utc)
    logger.info("=" * 60)
    logger.info("George starting run at %s", start_time.strftime("%Y-%m-%d %H:%M UTC"))
    logger.info("=" * 60)

    # Initialise Telegram early so we can send error notifications
    telegram = _init_telegram()

    # ------------------------------------------------------------------
    # 1. Scrape all sources
    # ------------------------------------------------------------------
    canvas_data = _run_safely("Canvas", _scrape_canvas, telegram)
    blackboard_data = _run_safely("Blackboard", _scrape_blackboard, telegram)
    calendar_data = _run_safely("Google Calendar", _scrape_calendar, telegram)
    gmail_data = _run_safely("Gmail", _scrape_gmail, telegram)

    # Alert if Blackboard session expired (actionable error)
    if blackboard_data.get("session_expired"):
        telegram.send_message(
            "*George Notice*\n\n"
            "Your Blackboard session has expired.\n"
            "Run `python main.py --setup-blackboard` to re-authenticate."
        )

    # ------------------------------------------------------------------
    # 2. Prioritise
    # ------------------------------------------------------------------
    logger.info("Building prioritised snapshot...")
    prioritizer = Prioritizer(lookahead_days=config.LOOKAHEAD_DAYS)
    snapshot = prioritizer.build_snapshot(
        canvas_data, blackboard_data, calendar_data, gmail_data
    )

    # ------------------------------------------------------------------
    # 3. Generate briefing via Claude
    # ------------------------------------------------------------------
    logger.info("Generating AI briefing...")
    generator = BriefingGenerator(
        api_key=config.ANTHROPIC_API_KEY,
        model=config.CLAUDE_MODEL,
        max_tokens=config.CLAUDE_MAX_TOKENS,
    )
    briefing = generator.generate(snapshot)

    # ------------------------------------------------------------------
    # 4. Save to markdown file
    # ------------------------------------------------------------------
    date_str = start_time.strftime("%Y-%m-%d")
    briefing_path = config.BRIEFINGS_DIR / f"george_briefing_{date_str}.md"
    briefing_path.write_text(briefing, encoding="utf-8")
    logger.info("Briefing saved to %s", briefing_path)

    # ------------------------------------------------------------------
    # 5. Send to Telegram
    # ------------------------------------------------------------------
    logger.info("Sending briefing to Telegram...")
    header = f"*George Daily Briefing — {start_time.strftime('%A %b %d')}*\n\n"
    success = telegram.send_briefing(header + briefing)

    elapsed = (datetime.now(timezone.utc) - start_time).total_seconds()
    logger.info("George run complete in %.1f seconds.", elapsed)

    return 0 if success else 1


# ============================================================================
# Safe per-source runner
# ============================================================================

def _run_safely(name: str, fn, telegram: TelegramBot) -> dict:
    """
    Call fn(), catch all exceptions, log and notify via Telegram,
    and always return a valid dict (possibly with only 'errors').
    """
    try:
        return fn()
    except Exception as exc:
        logger.error("%s scraper raised an exception: %s", name, exc, exc_info=True)
        try:
            telegram.send_error(name, exc)
        except Exception:
            pass
        return {"errors": [f"{name} failed: {exc}"], "assignments": [], "announcements": []}


# ============================================================================
# Individual scraper / integration functions
# ============================================================================

def _scrape_canvas() -> dict:
    scraper = CanvasScraper(
        base_url=config.CANVAS_BASE_URL,
        api_token=config.CANVAS_API_TOKEN,
        lookahead_days=config.LOOKAHEAD_DAYS,
    )
    try:
        return scraper.scrape_all()
    finally:
        scraper.close()


def _scrape_blackboard() -> dict:
    scraper = BlackboardScraper(
        base_url=config.BLACKBOARD_URL,
        username=config.BLACKBOARD_USERNAME,
        password=config.BLACKBOARD_PASSWORD,
        cookies_file=str(Path(__file__).parent / config.BLACKBOARD_COOKIES_FILE),
        headless=config.BLACKBOARD_HEADLESS,
        lookahead_days=config.LOOKAHEAD_DAYS,
    )
    return scraper.scrape_all()


def _scrape_calendar() -> dict:
    creds = Path(__file__).parent / config.GOOGLE_CREDENTIALS_FILE
    token = Path(__file__).parent / config.GOOGLE_TOKEN_FILE
    integration = GoogleCalendarIntegration(
        credentials_file=str(creds),
        token_file=str(token),
        calendar_ids=config.GOOGLE_CALENDAR_IDS,
        lookahead_days=config.LOOKAHEAD_DAYS,
    )
    return integration.fetch_all()


def _scrape_gmail() -> dict:
    creds = Path(__file__).parent / config.GOOGLE_CREDENTIALS_FILE
    token = Path(__file__).parent / config.GOOGLE_TOKEN_FILE
    integration = GmailIntegration(
        credentials_file=str(creds),
        token_file=str(token),
        search_query=config.GMAIL_SEARCH_QUERY,
    )
    return integration.fetch_all()


def _init_telegram() -> TelegramBot:
    return TelegramBot(
        token=config.TELEGRAM_BOT_TOKEN,
        chat_id=config.TELEGRAM_CHAT_ID,
    )


# ============================================================================
# Scheduler
# ============================================================================

def start_scheduler():
    """
    Block and run George every morning at 8 AM local time via the
    'schedule' library. Used when George is started with --schedule.
    """
    logger.info("Scheduler started — George will run at 08:00 every day.")
    logger.info("Press Ctrl+C to stop.")

    schedule.every().day.at("08:00").do(_scheduled_run)

    # Run once immediately on startup so you don't have to wait until 8 AM
    logger.info("Running immediately on startup...")
    _scheduled_run()

    while True:
        schedule.run_pending()
        time.sleep(30)


def _scheduled_run():
    try:
        code = run_george()
        if code != 0:
            logger.warning("George run finished with warnings.")
    except Exception as exc:
        logger.critical("George crashed: %s", exc, exc_info=True)
        try:
            telegram = _init_telegram()
            telegram.send_error("George scheduler", exc)
        except Exception:
            pass


# ============================================================================
# CLI
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="George — Personal Academic Assistant",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--schedule",
        action="store_true",
        help="Start the daily 8 AM scheduler (blocks until Ctrl+C)",
    )
    parser.add_argument(
        "--setup-blackboard",
        action="store_true",
        dest="setup_blackboard",
        help="Open a browser for interactive Blackboard login (first-time setup)",
    )
    parser.add_argument(
        "--test-telegram",
        action="store_true",
        dest="test_telegram",
        help="Send a test message to Telegram and exit",
    )
    parser.add_argument(
        "--dashboard",
        action="store_true",
        help="Start the local web dashboard on port 8765",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for the web dashboard (default: 8765)",
    )
    args = parser.parse_args()

    # Logging must be set up before anything else
    setup_logging(log_level=config.LOG_LEVEL, logs_dir=config.LOGS_DIR)

    # Early config validation
    errors = config.validate()
    if errors:
        for err in errors:
            logger.warning("Config warning: %s", err)

    # ------------------------------------------------------------------
    # Mode: interactive Blackboard setup
    # ------------------------------------------------------------------
    if args.setup_blackboard:
        logger.info("Starting Blackboard interactive setup...")
        scraper = BlackboardScraper(
            base_url=config.BLACKBOARD_URL,
            username=config.BLACKBOARD_USERNAME,
            password=config.BLACKBOARD_PASSWORD,
            cookies_file=str(Path(__file__).parent / config.BLACKBOARD_COOKIES_FILE),
            headless=False,
        )
        scraper.interactive_login()
        sys.exit(0)

    # ------------------------------------------------------------------
    # Mode: Telegram connectivity test
    # ------------------------------------------------------------------
    if args.test_telegram:
        telegram = _init_telegram()
        ok = telegram.test_connection()
        if ok:
            telegram.send_message("*George* is connected and ready! 🟢")
            logger.info("Telegram test passed.")
        else:
            logger.error("Telegram test FAILED. Check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
        sys.exit(0 if ok else 1)

    # ------------------------------------------------------------------
    # Mode: local web dashboard
    # ------------------------------------------------------------------
    if args.dashboard:
        from dashboard.server import run as run_dashboard
        run_dashboard(port=args.port)
        sys.exit(0)

    # ------------------------------------------------------------------
    # Mode: scheduled daily runner
    # ------------------------------------------------------------------
    if args.schedule:
        start_scheduler()
        sys.exit(0)

    # ------------------------------------------------------------------
    # Default: run once now
    # ------------------------------------------------------------------
    sys.exit(run_george())


if __name__ == "__main__":
    main()
