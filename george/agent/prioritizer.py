"""
Data normalisation and urgency scoring.

Takes raw data from all scrapers / integrations and produces a unified,
priority-ranked snapshot that the briefing generator consumes.

Urgency scoring formula (higher = more urgent):
  base = 100
  - Overdue:                   +200
  - Due within 24 hours:       +150
  - Due within 3 days:         +80
  - Due within 7 days:         +30
  - High point value (≥ 100):  +50
  - Mid point value (≥ 50):    +25
  - Not yet started:           +20
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


class Prioritizer:
    def __init__(self, lookahead_days: int = 7):
        self.lookahead_days = lookahead_days
        self._now = datetime.now(timezone.utc)

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def build_snapshot(
        self,
        canvas_data: Dict[str, Any],
        blackboard_data: Dict[str, Any],
        calendar_data: Dict[str, Any],
        gmail_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Merge, normalise, and rank data from all sources into a single
        structured snapshot.
        """
        assignments = []
        assignments.extend(self._normalise_assignments(canvas_data.get("assignments", [])))
        assignments.extend(self._normalise_assignments(blackboard_data.get("assignments", [])))

        assignments = self._score_and_sort(assignments)

        announcements = (
            canvas_data.get("announcements", []) +
            blackboard_data.get("announcements", [])
        )
        announcements.sort(key=lambda a: a.get("posted_at") or "", reverse=True)

        events = calendar_data.get("events", [])
        events_today = self._filter_today(events)
        events_this_week = self._filter_week(events)

        emails = gmail_data.get("messages", [])
        important_emails = [e for e in emails if e.get("important") or e.get("unread")]

        overdue = [a for a in assignments if a.get("overdue")]
        due_24h = [a for a in assignments if _hours_until(a["due_dt"], self._now) <= 24 and not a.get("overdue")]
        due_7d = [a for a in assignments if not a.get("overdue") and a["due_dt"] is not None]
        top3 = self._top3_priorities(assignments, events_today)

        all_errors = (
            canvas_data.get("errors", []) +
            blackboard_data.get("errors", []) +
            calendar_data.get("errors", []) +
            gmail_data.get("errors", [])
        )

        snapshot = {
            "generated_at": self._now.isoformat(),
            "lookahead_days": self.lookahead_days,
            # Ranked full list
            "all_assignments": assignments,
            # Filtered views
            "overdue": overdue,
            "due_24h": due_24h,
            "due_7d": due_7d,
            # Communication
            "announcements": announcements[:10],
            "important_emails": important_emails[:10],
            # Calendar
            "events_today": events_today,
            "events_this_week": events_this_week,
            # AI summary helpers
            "top3_today": top3,
            # Diagnostics
            "errors": all_errors,
            "canvas_courses": canvas_data.get("courses", []),
            "grades": canvas_data.get("grades", []),
        }

        logger.info(
            "Snapshot: %d assignments (%d overdue, %d due <24h), %d announcements",
            len(assignments), len(overdue), len(due_24h), len(announcements),
        )
        return snapshot

    # ------------------------------------------------------------------
    # Normalisation
    # ------------------------------------------------------------------

    def _normalise_assignments(self, raw: List[Dict]) -> List[Dict]:
        normalised = []
        for a in raw:
            due_dt = a.get("due_dt")
            if isinstance(due_dt, str):
                try:
                    from dateutil import parser as dp
                    due_dt = dp.parse(due_dt)
                    if due_dt.tzinfo is None:
                        due_dt = due_dt.replace(tzinfo=timezone.utc)
                except Exception:
                    due_dt = None

            normalised.append({
                "title": a.get("title", "Untitled"),
                "course_name": a.get("course_name", "Unknown Course"),
                "due_dt": due_dt,
                "due_at": due_dt.isoformat() if due_dt else "No due date",
                "points_possible": a.get("points_possible"),
                "submitted": bool(a.get("submitted")),
                "overdue": bool(a.get("overdue")) or (
                    due_dt is not None and due_dt < self._now and not a.get("submitted")
                ),
                "source": a.get("source", "unknown"),
                "html_url": a.get("html_url", ""),
                "urgency_score": 0,
            })
        return normalised

    # ------------------------------------------------------------------
    # Scoring
    # ------------------------------------------------------------------

    def _score_and_sort(self, assignments: List[Dict]) -> List[Dict]:
        for a in assignments:
            a["urgency_score"] = self._score(a)
        return sorted(assignments, key=lambda x: x["urgency_score"], reverse=True)

    def _score(self, a: Dict) -> int:
        score = 100
        due_dt = a.get("due_dt")
        hours = _hours_until(due_dt, self._now) if due_dt else None

        if a.get("overdue"):
            score += 200
        elif hours is not None:
            if hours <= 24:
                score += 150
            elif hours <= 72:
                score += 80
            elif hours <= 168:
                score += 30

        pts = a.get("points_possible")
        if pts is not None:
            if pts >= 100:
                score += 50
            elif pts >= 50:
                score += 25

        if not a.get("submitted"):
            score += 20

        return score

    # ------------------------------------------------------------------
    # Calendar helpers
    # ------------------------------------------------------------------

    def _filter_today(self, events: List[Dict]) -> List[Dict]:
        today = self._now.date()
        out = []
        for e in events:
            start_str = e.get("start", "")
            try:
                from dateutil import parser as dp
                dt = dp.parse(start_str)
                if dt.date() == today:
                    out.append(e)
            except Exception:
                pass
        return out

    def _filter_week(self, events: List[Dict]) -> List[Dict]:
        cutoff = self._now + timedelta(days=self.lookahead_days)
        out = []
        for e in events:
            start_str = e.get("start", "")
            try:
                from dateutil import parser as dp
                dt = dp.parse(start_str)
                if self._now <= dt <= cutoff:
                    out.append(e)
            except Exception:
                pass
        return out

    # ------------------------------------------------------------------
    # Top-3 priorities for today
    # ------------------------------------------------------------------

    def _top3_priorities(
        self, assignments: List[Dict], events_today: List[Dict]
    ) -> List[str]:
        items = []

        for a in assignments[:5]:
            if a.get("overdue"):
                items.append(f"[OVERDUE] {a['title']} — {a['course_name']}")
            elif a["due_dt"] and _hours_until(a["due_dt"], self._now) <= 24:
                items.append(f"[DUE TODAY] {a['title']} — {a['course_name']}")
            elif a["due_dt"] and _hours_until(a["due_dt"], self._now) <= 72:
                items.append(f"[DUE SOON] {a['title']} — {a['course_name']}")

        for e in events_today[:2]:
            items.append(f"[EVENT] {e['title']}")

        return items[:3] if items else ["No urgent tasks — stay ahead!"]


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _hours_until(due_dt: Any, now: datetime) -> float:
    if due_dt is None:
        return float("inf")
    if isinstance(due_dt, str):
        try:
            from dateutil import parser as dp
            due_dt = dp.parse(due_dt)
        except Exception:
            return float("inf")
    if due_dt.tzinfo is None:
        due_dt = due_dt.replace(tzinfo=timezone.utc)
    delta = (due_dt - now).total_seconds() / 3600
    return delta
