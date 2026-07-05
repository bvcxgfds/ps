"""Configuration loading for the PrintEzy PrinterService."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
import os


BASE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class AppConfig:
    """Application settings loaded from environment variables."""

    backend_url: str
    printer_check_interval: float
    queue_check_interval: float
    default_printer: str
    log_dir: Path

    @classmethod
    def load(cls) -> "AppConfig":
        """Load configuration from .env and process environment variables."""
        load_dotenv(BASE_DIR / ".env")
        return cls(
            backend_url=os.getenv("BACKEND_URL", "http://127.0.0.1:5000").rstrip("/"),
            printer_check_interval=_read_float("PRINTER_CHECK_INTERVAL", 5.0),
            queue_check_interval=_read_float("QUEUE_CHECK_INTERVAL", 1.0),
            default_printer=os.getenv("DEFAULT_PRINTER", ""),
            log_dir=BASE_DIR / "logs",
        )


def _read_float(name: str, default: float) -> float:
    """Read a positive float environment variable with a safe fallback."""
    raw_value = os.getenv(name)
    if not raw_value:
        return default
    try:
        value = float(raw_value)
        return value if value > 0 else default
    except ValueError:
        return default
