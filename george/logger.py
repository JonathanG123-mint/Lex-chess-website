"""
Shared logging configuration.
Call setup_logging() once at startup; all modules use logging.getLogger(__name__).
"""

import logging
import sys
from pathlib import Path
from datetime import datetime

try:
    import colorlog
    _HAS_COLORLOG = True
except ImportError:
    _HAS_COLORLOG = False


def setup_logging(log_level: str = "INFO", logs_dir: Path = None) -> None:
    level = getattr(logging, log_level.upper(), logging.INFO)
    handlers = []

    # Console handler (coloured if available)
    if _HAS_COLORLOG:
        console = colorlog.StreamHandler(sys.stdout)
        console.setFormatter(colorlog.ColoredFormatter(
            "%(log_color)s%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%H:%M:%S",
            log_colors={
                "DEBUG": "cyan",
                "INFO": "green",
                "WARNING": "yellow",
                "ERROR": "red",
                "CRITICAL": "bold_red",
            },
        ))
    else:
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        ))
    handlers.append(console)

    # File handler
    if logs_dir:
        logs_dir = Path(logs_dir)
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = logs_dir / f"george_{datetime.now():%Y-%m-%d}.log"
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        ))
        handlers.append(file_handler)

    logging.basicConfig(level=level, handlers=handlers, force=True)

    # Quiet noisy third-party loggers
    for noisy in ("urllib3", "httpx", "httpcore", "asyncio", "selenium", "playwright"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
