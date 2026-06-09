"""
Claude-powered briefing generator.

Sends the prioritised snapshot to Claude and receives a structured daily
briefing in plain English. The briefing is returned as a Markdown string
suitable for Telegram, a markdown file, and the web dashboard.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict

from anthropic import Anthropic, APIError

logger = logging.getLogger(__name__)

# System prompt that shapes George's persona and output format
SYSTEM_PROMPT = """You are George, a highly capable personal academic assistant.
Your job is to analyse a student's full academic workload and produce a clear,
actionable daily briefing. Be direct, prioritise ruthlessly, and never pad with
filler. Use plain language. The student trusts your judgment.

Output format (use Markdown):
1. A brief "Good morning" line with today's date
2. **Top 3 Priorities for Today** — numbered list, one sentence each
3. **Overdue / Urgent** — anything past its deadline or due within 24 h
4. **Due This Week** — table: Assignment | Course | Due | Points | Status
5. **New Announcements** — bullet list of anything professors posted
6. **Calendar Today** — today's events in time order
7. **Important Emails** — subject + sender for flagged messages
8. **Grade Snapshot** — current standing in each course
9. A closing motivational sentence (one line, no clichés)

If a section has no data, write "(none)" — never omit sections.
Be concise. Total briefing should fit in a Telegram message (≈ 3 000 chars)."""


class BriefingGenerator:
    def __init__(
        self,
        api_key: str,
        model: str = "claude-opus-4-8",
        max_tokens: int = 4096,
    ):
        if not api_key:
            raise ValueError("ANTHROPIC_API_KEY must be set in .env")
        self.client = Anthropic(api_key=api_key)
        self.model = model
        self.max_tokens = max_tokens

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def generate(self, snapshot: Dict[str, Any]) -> str:
        """
        Given a prioritised snapshot from Prioritizer.build_snapshot(),
        call Claude and return the full briefing as a Markdown string.
        Falls back to a plain-text summary if the API call fails.
        """
        user_prompt = self._build_prompt(snapshot)
        logger.info("Calling Claude (%s) to generate briefing...", self.model)

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_prompt}],
            )
            briefing = response.content[0].text
            logger.info(
                "Briefing generated — %d chars, %d input tokens, %d output tokens",
                len(briefing),
                response.usage.input_tokens,
                response.usage.output_tokens,
            )
            return briefing

        except APIError as exc:
            logger.error("Claude API error: %s", exc)
            return self._fallback_briefing(snapshot)
        except Exception as exc:
            logger.error("Unexpected error generating briefing: %s", exc, exc_info=True)
            return self._fallback_briefing(snapshot)

    # ------------------------------------------------------------------
    # Prompt construction
    # ------------------------------------------------------------------

    def _build_prompt(self, snapshot: Dict[str, Any]) -> str:
        now = datetime.now(timezone.utc)
        lines = [
            f"Today is {now.strftime('%A, %B %d, %Y')} (UTC).",
            "",
            "## Overdue Assignments",
        ]

        overdue = snapshot.get("overdue", [])
        if overdue:
            for a in overdue:
                lines.append(f"- {a['title']} | {a['course_name']} | WAS DUE: {a['due_at']} | {a['points_possible'] or '?'} pts")
        else:
            lines.append("(none)")

        lines += ["", "## Assignments Due This Week (sorted by urgency)"]
        due_7d = snapshot.get("due_7d", [])
        if due_7d:
            for a in due_7d:
                hours = _hours_fmt(a.get("due_dt"), now)
                submitted = "✓ submitted" if a.get("submitted") else "not submitted"
                lines.append(
                    f"- {a['title']} | {a['course_name']} | {a['due_at']} "
                    f"({hours}) | {a['points_possible'] or '?'} pts | {submitted}"
                )
        else:
            lines.append("(none)")

        lines += ["", "## New Announcements"]
        for ann in snapshot.get("announcements", [])[:8]:
            lines.append(f"- [{ann.get('source','').upper()}] {ann.get('title','')} — {ann.get('message','')[:200]}")
        if not snapshot.get("announcements"):
            lines.append("(none)")

        lines += ["", "## Today's Calendar Events"]
        for evt in snapshot.get("events_today", []):
            lines.append(f"- {evt.get('start','')} — {evt.get('title','')}")
        if not snapshot.get("events_today"):
            lines.append("(none)")

        lines += ["", "## Important / Unread Emails"]
        for email in snapshot.get("important_emails", [])[:8]:
            lines.append(f"- From: {email.get('from','')} | Subject: {email.get('subject','')} | {email.get('snippet','')[:150]}")
        if not snapshot.get("important_emails"):
            lines.append("(none)")

        lines += ["", "## Current Grades"]
        for g in snapshot.get("grades", []):
            score = g.get("current_score") or g.get("final_score") or "N/A"
            grade = g.get("current_grade") or ""
            lines.append(f"- {g.get('course_name','Unknown')}: {score}% {grade}")
        if not snapshot.get("grades"):
            lines.append("(none)")

        lines += ["", "## This Week's Calendar (next 7 days)"]
        for evt in snapshot.get("events_this_week", [])[:10]:
            lines.append(f"- {evt.get('start','')[:10]} — {evt.get('title','')}")
        if not snapshot.get("events_this_week"):
            lines.append("(none)")

        if snapshot.get("errors"):
            lines += ["", "## Data Collection Errors (some sources may be incomplete)"]
            for err in snapshot["errors"]:
                lines.append(f"- {err}")

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Fallback (no AI)
    # ------------------------------------------------------------------

    def _fallback_briefing(self, snapshot: Dict[str, Any]) -> str:
        """Generate a plain-text briefing without Claude when the API is unavailable."""
        now = datetime.now(timezone.utc)
        lines = [
            f"# George Daily Briefing — {now.strftime('%A, %B %d, %Y')}",
            "*(Claude API unavailable — plain-text fallback)*",
            "",
            "## Top Priorities",
        ]
        for item in snapshot.get("top3_today", []):
            lines.append(f"1. {item}")

        lines += ["", "## Overdue"]
        for a in snapshot.get("overdue", []):
            lines.append(f"- **{a['title']}** ({a['course_name']}) — was due {a['due_at']}")

        lines += ["", "## Due This Week"]
        for a in snapshot.get("due_7d", [])[:10]:
            lines.append(f"- {a['title']} ({a['course_name']}) — {a['due_at']}")

        if snapshot.get("errors"):
            lines += ["", "## Errors"]
            for e in snapshot["errors"]:
                lines.append(f"- {e}")

        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _hours_fmt(due_dt: Any, now: Any) -> str:
    if due_dt is None:
        return "no deadline"
    try:
        from datetime import timezone as tz
        if hasattr(due_dt, "tzinfo") and due_dt.tzinfo is None:
            due_dt = due_dt.replace(tzinfo=tz.utc)
        delta = due_dt - now
        hours = delta.total_seconds() / 3600
        if hours < 0:
            return f"{abs(hours):.0f}h overdue"
        if hours < 24:
            return f"{hours:.0f}h left"
        return f"{hours/24:.1f}d left"
    except Exception:
        return ""
