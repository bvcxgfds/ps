"""Printer status monitor thread."""

from __future__ import annotations

import threading
from logging import Logger

from backend import BackendClient
from printer_manager import PrinterManager


class PrinterStatusMonitor(threading.Thread):
    """Polls printer status and emits events only when the status changes."""

    def __init__(
        self,
        printer_name: str,
        printer_manager: PrinterManager,
        backend: BackendClient,
        logger: Logger,
        stop_event: threading.Event,
        interval_seconds: float,
    ) -> None:
        super().__init__(name="PrinterStatusMonitor", daemon=True)
        self.printer_name = printer_name
        self.printer_manager = printer_manager
        self.backend = backend
        self.logger = logger
        self.stop_event = stop_event
        self.interval_seconds = interval_seconds
        self._last_status: str | None = None

    def run(self) -> None:
        """Monitor status until shutdown is requested."""
        while not self.stop_event.is_set():
            try:
                status = self.printer_manager.get_printer_status(self.printer_name)
                if status != self._last_status:
                    self._last_status = status
                    self._handle_status_change(status)
            except Exception as exc:
                self.logger.error("Printer status monitor failed: %s", exc, exc_info=True)
                print(f"[ERROR] Printer status monitor failed: {exc}")
            self.stop_event.wait(self.interval_seconds)

    def _handle_status_change(self, status: str) -> None:
        """Log, print, and send a status change event."""
        warning_states = {
            "DISCONNECTED",
            "OFFLINE",
            "PAPER_OUT",
            "PAPER_JAM",
            "ERROR",
            "NOT_INSTALLED",
            "Unknown",
        }
        level = "WARNING" if status in warning_states else "INFO"
        message = f"Printer {status}: {self.printer_name}"
        if level == "WARNING":
            self.logger.warning(message)
        else:
            self.logger.info(message)
        print(f"[{level}] {message}")
        self.backend.send_event(
            "PRINTER_STATUS_CHANGED",
            {"printer": self.printer_name, "status": status},
        )
