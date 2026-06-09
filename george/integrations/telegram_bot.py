"""
Telegram delivery integration.

Uses the Bot API synchronously so it can be called from anywhere in George
without needing an async event loop. Splits messages longer than Telegram's
4096-character limit into multiple parts automatically.
"""

import logging
from typing import Optional

import requests
from tenacity import retry, stop_after_attempt, wait_exponential, before_sleep_log

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org/bot{token}/{method}"
MAX_MSG_LEN = 4096


class TelegramBot:
    def __init__(self, token: str, chat_id: str):
        if not token or not chat_id:
            raise ValueError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set in .env")
        self.token = token
        self.chat_id = str(chat_id)
        self.session = requests.Session()

    def _url(self, method: str) -> str:
        return TELEGRAM_API_BASE.format(token=self.token, method=method)

    @retry(
        stop=stop_after_attempt(4),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def _post(self, method: str, payload: dict) -> dict:
        resp = self.session.post(self._url(method), json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data.get('description')}")
        return data

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def send_message(self, text: str, parse_mode: str = "Markdown") -> bool:
        """
        Send a text message. Automatically splits messages that exceed the
        4096-character Telegram limit.
        """
        if not text:
            return True

        chunks = _split_message(text, MAX_MSG_LEN)
        all_ok = True
        for chunk in chunks:
            try:
                self._post("sendMessage", {
                    "chat_id": self.chat_id,
                    "text": chunk,
                    "parse_mode": parse_mode,
                    "disable_web_page_preview": True,
                })
            except Exception as exc:
                logger.error("Telegram send failed: %s", exc)
                all_ok = False
                # Try plain text fallback if Markdown caused a parse error
                try:
                    self._post("sendMessage", {
                        "chat_id": self.chat_id,
                        "text": chunk,
                        "disable_web_page_preview": True,
                    })
                    all_ok = True
                except Exception as exc2:
                    logger.error("Telegram plain-text fallback also failed: %s", exc2)
        return all_ok

    def send_error(self, context: str, error: Exception) -> bool:
        """Send a formatted error notification."""
        text = (
            f"*George ERROR*\n\n"
            f"*Context:* `{context}`\n"
            f"*Error:* `{type(error).__name__}: {error}`\n\n"
            f"Check `george/logs/` for the full traceback."
        )
        logger.error("Sending error notification to Telegram: %s — %s", context, error)
        return self.send_message(text)

    def send_briefing(self, briefing_text: str) -> bool:
        """Send the daily briefing (wrapper for clarity)."""
        return self.send_message(briefing_text)

    def test_connection(self) -> bool:
        """Verify the bot token and chat ID are valid."""
        try:
            info = self._post("getMe", {})
            logger.info("Telegram bot connected: @%s", info["result"].get("username"))
            return True
        except Exception as exc:
            logger.error("Telegram connection test failed: %s", exc)
            return False


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _split_message(text: str, max_len: int) -> list[str]:
    """
    Split a message into chunks at paragraph boundaries where possible,
    never exceeding max_len characters.
    """
    if len(text) <= max_len:
        return [text]

    chunks = []
    while text:
        if len(text) <= max_len:
            chunks.append(text)
            break
        # Find the last paragraph break before max_len
        split_at = text.rfind("\n\n", 0, max_len)
        if split_at == -1:
            split_at = text.rfind("\n", 0, max_len)
        if split_at == -1:
            split_at = max_len
        chunks.append(text[:split_at].rstrip())
        text = text[split_at:].lstrip()

    return chunks
