"""
Canvas LMS scraper using the Canvas REST API.

Requires an API token generated from:
  Canvas > Account > Settings > New Access Token

No browser / 2FA needed — the token authenticates all requests directly.
Handles pagination automatically and retries transient failures up to 3 times.
"""

import logging
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

import requests
from tenacity import retry, stop_after_attempt, wait_exponential, before_sleep_log

logger = logging.getLogger(__name__)


class CanvasScraper:
    def __init__(self, base_url: str, api_token: str, lookahead_days: int = 7):
        if not base_url or not api_token:
            raise ValueError("CANVAS_BASE_URL and CANVAS_API_TOKEN must be set in .env")
        self.base_url = base_url.rstrip("/")
        self.lookahead_days = lookahead_days
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {api_token}",
            "Accept": "application/json",
        })

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def _get(self, endpoint: str, params: Optional[Dict] = None) -> Any:
        """Single-page GET with retry."""
        url = f"{self.base_url}/api/v1/{endpoint}"
        resp = self.session.get(url, params=params, timeout=30)
        resp.raise_for_status()
        return resp

    def _get_all(self, endpoint: str, params: Optional[Dict] = None) -> List[Dict]:
        """
        Paginated GET — follows the Canvas 'Link: <...>; rel="next"' header
        and accumulates all pages into a single list.
        """
        params = params or {}
        params.setdefault("per_page", 100)
        url = f"{self.base_url}/api/v1/{endpoint}"
        results: List[Dict] = []

        while url:
            try:
                resp = self._get_raw(url, params)
                data = resp.json()
                if isinstance(data, list):
                    results.extend(data)
                else:
                    return data  # single-object endpoints
                url = self._next_page(resp)
                params = {}  # params only on first request
            except requests.HTTPError as exc:
                logger.error("Canvas API error %s on %s: %s", exc.response.status_code, url, exc)
                raise

        return results

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def _get_raw(self, url: str, params: Optional[Dict] = None):
        resp = self.session.get(url, params=params, timeout=30)
        resp.raise_for_status()
        return resp

    @staticmethod
    def _next_page(response: requests.Response) -> Optional[str]:
        """Extract next-page URL from Canvas Link header."""
        link_header = response.headers.get("Link", "")
        for part in link_header.split(","):
            segments = part.strip().split(";")
            if len(segments) == 2 and 'rel="next"' in segments[1]:
                return segments[0].strip().strip("<>")
        return None

    # ------------------------------------------------------------------
    # Public API methods
    # ------------------------------------------------------------------

    def get_courses(self) -> List[Dict]:
        """Return all currently active courses."""
        logger.info("Fetching Canvas courses...")
        courses = self._get_all("courses", {
            "enrollment_state": "active",
            "include[]": ["term", "total_scores", "current_grading_period_scores"],
        })
        logger.info("Found %d active Canvas courses", len(courses))
        return courses

    def get_assignments(self, course_id: int, course_name: str) -> List[Dict]:
        """
        Return assignments for one course that are not yet submitted
        or are due within the lookahead window.
        """
        now = datetime.now(timezone.utc)
        cutoff = now + timedelta(days=self.lookahead_days)

        assignments = self._get_all(f"courses/{course_id}/assignments", {
            "include[]": ["submission", "score_statistics"],
            "order_by": "due_at",
            "per_page": 100,
        })

        enriched = []
        for a in assignments:
            due_str = a.get("due_at")
            due_dt = datetime.fromisoformat(due_str.replace("Z", "+00:00")) if due_str else None

            submission = a.get("submission") or {}
            submitted = submission.get("workflow_state") in ("submitted", "graded")

            # Skip graded / far-future assignments
            if submitted and submission.get("workflow_state") == "graded":
                continue
            if due_dt and due_dt > cutoff:
                continue

            enriched.append({
                "id": a["id"],
                "title": a.get("name", "Untitled"),
                "course_name": course_name,
                "course_id": course_id,
                "due_at": due_str,
                "due_dt": due_dt,
                "points_possible": a.get("points_possible"),
                "submission_types": a.get("submission_types", []),
                "submitted": submitted,
                "score": submission.get("score"),
                "workflow_state": submission.get("workflow_state", "unsubmitted"),
                "html_url": a.get("html_url", ""),
                "source": "canvas",
                "overdue": bool(due_dt and due_dt < now and not submitted),
            })

        return enriched

    def get_announcements(self, course_ids: List[int]) -> List[Dict]:
        """Return recent announcements across all courses."""
        if not course_ids:
            return []
        params = {
            "context_codes[]": [f"course_{cid}" for cid in course_ids],
            "per_page": 30,
        }
        raw = self._get_all("announcements", params)
        announcements = []
        for a in raw:
            announcements.append({
                "id": a.get("id"),
                "title": a.get("title", ""),
                "message": _strip_html(a.get("message", "")),
                "posted_at": a.get("posted_at"),
                "author": a.get("author", {}).get("display_name", "Unknown"),
                "course_id": a.get("context_code", "").replace("course_", ""),
                "url": a.get("html_url", ""),
                "source": "canvas",
            })
        return announcements

    def get_grades(self, course_id: int) -> Optional[Dict]:
        """Return the student's current grade for one course."""
        enrollments = self._get_all(f"courses/{course_id}/enrollments", {
            "type[]": "StudentEnrollment",
            "state[]": "active",
        })
        if enrollments:
            e = enrollments[0]
            grades = e.get("grades", {})
            return {
                "course_id": course_id,
                "current_score": grades.get("current_score"),
                "final_score": grades.get("final_score"),
                "current_grade": grades.get("current_grade"),
            }
        return None

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def scrape_all(self) -> Dict[str, Any]:
        """
        Scrape all Canvas data and return a structured dict.
        Partial failures per-course are logged but don't abort the run.
        """
        result: Dict[str, Any] = {
            "courses": [],
            "assignments": [],
            "announcements": [],
            "grades": [],
            "errors": [],
        }

        try:
            courses = self.get_courses()
            result["courses"] = courses
        except Exception as exc:
            msg = f"Failed to fetch Canvas courses: {exc}"
            logger.error(msg)
            result["errors"].append(msg)
            return result

        course_ids = []
        for course in courses:
            cid = course["id"]
            cname = course.get("name", f"Course {cid}")
            course_ids.append(cid)

            try:
                assignments = self.get_assignments(cid, cname)
                result["assignments"].extend(assignments)
            except Exception as exc:
                msg = f"Canvas assignments failed for {cname}: {exc}"
                logger.error(msg)
                result["errors"].append(msg)

            try:
                grade = self.get_grades(cid)
                if grade:
                    grade["course_name"] = cname
                    result["grades"].append(grade)
            except Exception as exc:
                logger.warning("Canvas grade fetch failed for %s: %s", cname, exc)

        try:
            result["announcements"] = self.get_announcements(course_ids)
        except Exception as exc:
            msg = f"Canvas announcements failed: {exc}"
            logger.error(msg)
            result["errors"].append(msg)

        logger.info(
            "Canvas scrape complete — %d assignments, %d announcements, %d courses",
            len(result["assignments"]),
            len(result["announcements"]),
            len(result["courses"]),
        )
        return result

    def close(self):
        self.session.close()


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _strip_html(html: str) -> str:
    """Very lightweight HTML tag stripper (no external deps)."""
    import re
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    return text.strip()
