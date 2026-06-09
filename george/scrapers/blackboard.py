"""
Blackboard LMS scraper using Playwright.

Authentication strategy:
  1. On the very first run, open a real browser so you can log in manually
     and complete Duo Mobile 2FA. The session cookies are then saved.
  2. On subsequent runs, reload those cookies and verify the session is
     still valid. If it has expired, send a Telegram alert and skip.

Run the initial setup with:
    python main.py --setup-blackboard

This opens a visible Chromium window, lets you authenticate, then saves
the session to BLACKBOARD_COOKIES_FILE (.env).
"""

import json
import logging
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from tenacity import retry, stop_after_attempt, wait_exponential, before_sleep_log

logger = logging.getLogger(__name__)

# Playwright is imported lazily so the rest of George still works if it is
# not installed (e.g., during unit tests).
try:
    from playwright.sync_api import sync_playwright, Page, Browser, BrowserContext, TimeoutError as PWTimeout
    _PLAYWRIGHT_AVAILABLE = True
except ImportError:
    _PLAYWRIGHT_AVAILABLE = False
    logger.warning("Playwright not installed — Blackboard scraper disabled. Run: pip install playwright && playwright install chromium")


class BlackboardScraper:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        cookies_file: str = "george_bb_session.json",
        headless: bool = False,
        lookahead_days: int = 7,
    ):
        if not _PLAYWRIGHT_AVAILABLE:
            raise RuntimeError("Playwright is required for Blackboard scraping.")
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.cookies_file = Path(cookies_file)
        self.headless = headless
        self.lookahead_days = lookahead_days
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None

    # ------------------------------------------------------------------
    # Browser lifecycle
    # ------------------------------------------------------------------

    def _start_browser(self, headless: Optional[bool] = None) -> BrowserContext:
        """Launch Chromium and return a browser context."""
        if headless is None:
            headless = self.headless
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=headless,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        self._context = self._browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
        )
        return self._context

    def close(self):
        if self._context:
            self._context.close()
        if self._browser:
            self._browser.close()
        if self._playwright:
            self._playwright.stop()

    # ------------------------------------------------------------------
    # Cookie management
    # ------------------------------------------------------------------

    def _save_cookies(self):
        cookies = self._context.cookies()
        self.cookies_file.write_text(json.dumps(cookies, indent=2))
        logger.info("Blackboard session cookies saved to %s", self.cookies_file)

    def _load_cookies(self) -> bool:
        if not self.cookies_file.exists():
            return False
        cookies = json.loads(self.cookies_file.read_text())
        if not cookies:
            return False
        self._context.add_cookies(cookies)
        logger.info("Loaded %d Blackboard cookies from %s", len(cookies), self.cookies_file)
        return True

    def _is_session_valid(self, page: Page) -> bool:
        """Navigate to Blackboard home and check we're not on a login page."""
        try:
            page.goto(f"{self.base_url}/ultra/institution-page", timeout=20_000)
            page.wait_for_load_state("networkidle", timeout=15_000)
            # If redirected to login, session expired
            return "login" not in page.url.lower() and "signin" not in page.url.lower()
        except PWTimeout:
            return False

    # ------------------------------------------------------------------
    # First-time setup (interactive browser)
    # ------------------------------------------------------------------

    def interactive_login(self):
        """
        Open a visible browser, let the user log in and complete Duo 2FA,
        then save the resulting cookies. Called once via --setup-blackboard.
        """
        logger.info("Opening visible browser for Blackboard login. Complete 2FA when prompted.")
        context = self._start_browser(headless=False)
        page = context.new_page()

        page.goto(self.base_url, timeout=30_000)

        # Pre-fill username / password if the page has standard fields
        try:
            page.fill("#user_id", self.username, timeout=5_000)
            page.fill("#password", self.password, timeout=5_000)
            page.click("#entry-login", timeout=5_000)
        except Exception:
            logger.info("Could not auto-fill login form — please log in manually in the browser.")

        # Wait for the user to finish Duo 2FA and land on a dashboard page
        print("\n" + "=" * 60)
        print("ACTION REQUIRED: Log in to Blackboard in the browser window.")
        print("Complete any Duo Mobile / MFA prompts.")
        print("Once you can see the Blackboard dashboard, press ENTER here.")
        print("=" * 60 + "\n")
        input("Press ENTER after you are fully logged in > ")

        self._save_cookies()
        logger.info("Blackboard setup complete. Cookies saved.")
        self.close()

    # ------------------------------------------------------------------
    # Scraping helpers
    # ------------------------------------------------------------------

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=3, max=15),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def _navigate(self, page: Page, url: str, timeout: int = 25_000):
        page.goto(url, timeout=timeout)
        page.wait_for_load_state("domcontentloaded", timeout=timeout)

    def _scrape_courses(self, page: Page) -> List[Dict]:
        """Return a list of course dicts from the Blackboard course list page."""
        self._navigate(page, f"{self.base_url}/ultra/course")
        courses = []
        try:
            page.wait_for_selector("[data-ng-controller='CourseListCtrl'], .course-list, [class*='course-card']", timeout=10_000)
        except PWTimeout:
            logger.warning("Blackboard course list selector timed out — page structure may have changed")
            return courses

        # Try Ultra course cards first
        cards = page.query_selector_all("[bb-course-card], [data-course-id], .course-card")
        for card in cards:
            try:
                name = card.query_selector("[class*='course-name'], [class*='title']")
                link = card.query_selector("a[href]")
                courses.append({
                    "name": name.inner_text().strip() if name else "Unknown",
                    "url": self.base_url + link.get_attribute("href") if link else "",
                    "id": card.get_attribute("data-course-id") or "",
                })
            except Exception as exc:
                logger.debug("Error parsing course card: %s", exc)

        logger.info("Blackboard: found %d courses", len(courses))
        return courses

    def _scrape_assignments_for_course(self, page: Page, course: Dict) -> List[Dict]:
        """Scrape assignments from a single Blackboard course."""
        if not course.get("url"):
            return []

        assignments = []
        now = datetime.now(timezone.utc)
        cutoff = now + timedelta(days=self.lookahead_days)

        try:
            # Navigate to the course's gradebook / activity stream
            self._navigate(page, course["url"], timeout=20_000)

            # Try the "Upcoming" or "Due Dates" section in Ultra
            due_items = page.query_selector_all(
                "[class*='due-date'], [data-due-date], [class*='assignment-due']"
            )
            for item in due_items:
                try:
                    title_el = item.query_selector("[class*='title'], [class*='name'], h3, h4")
                    due_el = item.query_selector("[class*='due'], [class*='date']")
                    title = title_el.inner_text().strip() if title_el else "Unknown Assignment"
                    due_text = due_el.inner_text().strip() if due_el else ""

                    due_dt = _parse_bb_date(due_text)
                    if due_dt and due_dt > cutoff:
                        continue

                    assignments.append({
                        "title": title,
                        "course_name": course["name"],
                        "due_at": due_dt.isoformat() if due_dt else None,
                        "due_dt": due_dt,
                        "submitted": False,
                        "source": "blackboard",
                        "overdue": bool(due_dt and due_dt < now),
                        "html_url": course["url"],
                        "points_possible": None,
                    })
                except Exception as exc:
                    logger.debug("Error parsing BB assignment item: %s", exc)

        except Exception as exc:
            logger.warning("Could not scrape assignments for BB course '%s': %s", course["name"], exc)

        return assignments

    def _scrape_announcements(self, page: Page) -> List[Dict]:
        """Scrape recent announcements from the Blackboard activity stream."""
        announcements = []
        try:
            self._navigate(page, f"{self.base_url}/ultra/activity-stream", timeout=20_000)
            items = page.query_selector_all("[class*='announcement'], [class*='activity-item']")
            for item in items[:20]:
                try:
                    title_el = item.query_selector("[class*='title'], h3, h4, strong")
                    body_el = item.query_selector("[class*='body'], [class*='content'], p")
                    title = title_el.inner_text().strip() if title_el else "Announcement"
                    body = body_el.inner_text().strip() if body_el else ""
                    announcements.append({
                        "title": title,
                        "message": body,
                        "posted_at": None,
                        "source": "blackboard",
                    })
                except Exception as exc:
                    logger.debug("Error parsing BB announcement: %s", exc)
        except Exception as exc:
            logger.warning("Could not scrape BB announcements: %s", exc)
        return announcements

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def scrape_all(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "courses": [],
            "assignments": [],
            "announcements": [],
            "errors": [],
            "session_expired": False,
        }

        if not self.base_url or not self.username:
            result["errors"].append("Blackboard credentials not configured")
            return result

        context = self._start_browser()
        page = context.new_page()

        try:
            # Restore saved session
            if not self._load_cookies():
                msg = (
                    "No Blackboard session cookies found. "
                    "Run: python main.py --setup-blackboard"
                )
                logger.warning(msg)
                result["errors"].append(msg)
                result["session_expired"] = True
                return result

            if not self._is_session_valid(page):
                msg = (
                    "Blackboard session has expired. "
                    "Run: python main.py --setup-blackboard to re-authenticate."
                )
                logger.warning(msg)
                result["errors"].append(msg)
                result["session_expired"] = True
                return result

            logger.info("Blackboard session is valid. Starting scrape...")

            courses = self._scrape_courses(page)
            result["courses"] = courses

            for course in courses:
                try:
                    asgn = self._scrape_assignments_for_course(page, course)
                    result["assignments"].extend(asgn)
                except Exception as exc:
                    msg = f"BB assignment scrape failed for '{course['name']}': {exc}"
                    logger.error(msg)
                    result["errors"].append(msg)

            result["announcements"] = self._scrape_announcements(page)

            logger.info(
                "Blackboard scrape complete — %d assignments, %d announcements",
                len(result["assignments"]),
                len(result["announcements"]),
            )

        except Exception as exc:
            msg = f"Blackboard scrape failed: {exc}"
            logger.error(msg, exc_info=True)
            result["errors"].append(msg)
        finally:
            self.close()

        return result


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _parse_bb_date(text: str) -> Optional[datetime]:
    """
    Best-effort parse of various Blackboard date strings like:
    "Due Jan 15 at 11:59 PM", "January 15, 2025", "01/15/2025 11:59 PM"
    """
    if not text:
        return None
    from dateutil import parser as dateparser
    try:
        dt = dateparser.parse(text, fuzzy=True)
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None
