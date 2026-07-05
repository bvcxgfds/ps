"""Backend communication client for PrintEzy events."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from logging import Logger
from typing import Any

import requests


class BackendClient:
    """Sends printer and queue events to a backend service.

    The current implementation prints event JSON to the console. The requests
    import and URL handling are intentionally present so POST integration can be
    enabled later without changing monitor code.
    """

    def __init__(self, backend_url: str, logger: Logger) -> None:
        self.backend_url = backend_url
        self.logger = logger

    def send_event(self, event_type: str, data: dict[str, Any]) -> None:
        """Send an event to the backend, never allowing backend errors to crash monitors."""
        payload = {
            "event": event_type,
            "time": datetime.now(timezone.utc).isoformat(),
            **data,
        }

        try:
            self.logger.info("Backend request: %s", payload)
            print(json.dumps(payload, default=str, ensure_ascii=False))
            # Future Flask integration:
            # requests.post(f"{self.backend_url}/printer-events", json=payload, timeout=5).raise_for_status()
        except requests.RequestException as exc:
            self.logger.error("Backend unavailable: %s", exc, exc_info=True)
            print(f"[ERROR] Backend unavailable: {exc}")
        except Exception as exc:
            self.logger.error("Backend event failed: %s", exc, exc_info=True)
            print(f"[ERROR] Backend event failed: {exc}")
