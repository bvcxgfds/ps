"""Entry point for the PrintEzy Windows PrinterService."""

from __future__ import annotations

import platform
import argparse
import json
import signal
import sys
import threading
from typing import Optional

from backend import BackendClient
from config import AppConfig
from job_tracker import JobTracker
from logger import get_logger
from printer_manager import PrinterManager
from printer_status_monitor import PrinterStatusMonitor
from queue_monitor import QueueMonitor


class PrinterService:
    """Coordinates printer discovery, status monitoring, and queue monitoring."""

    def __init__(self) -> None:
        self.config = AppConfig.load()
        self.logger = get_logger()
        self.stop_event = threading.Event()
        self.backend = BackendClient(self.config.backend_url, self.logger)
        self.printer_manager = PrinterManager(self.logger)
        self.job_tracker = JobTracker()
        self.status_monitor: Optional[PrinterStatusMonitor] = None
        self.queue_monitor: Optional[QueueMonitor] = None

    def run(self, diagnostics: bool = False) -> int:
        """Run the service until Ctrl+C or a termination signal is received."""
        if platform.system() != "Windows":
            self.logger.error("This service supports Windows 10/11 only.")
            print("[ERROR] This service supports Windows 10/11 only.")
            return 1

        if diagnostics:
            return self.run_diagnostics()

        self._install_signal_handlers()
        self.logger.info("Application start")
        print("[INFO] PrintEzy PrinterService starting")

        printer_name = self._select_printer()
        if not printer_name:
            self.logger.error("No installed printers were found.")
            print("[ERROR] No installed printers were found.")
            return 1

        self.status_monitor = PrinterStatusMonitor(
            printer_name=printer_name,
            printer_manager=self.printer_manager,
            backend=self.backend,
            logger=self.logger,
            stop_event=self.stop_event,
            interval_seconds=self.config.printer_check_interval,
        )
        self.queue_monitor = QueueMonitor(
            printer_name=printer_name,
            printer_manager=self.printer_manager,
            job_tracker=self.job_tracker,
            backend=self.backend,
            logger=self.logger,
            stop_event=self.stop_event,
            interval_seconds=self.config.queue_check_interval,
        )

        self.status_monitor.start()
        self.queue_monitor.start()
        print("[INFO] Monitoring started. Press Ctrl+C to stop.")

        try:
            while not self.stop_event.is_set():
                self.stop_event.wait(timeout=0.5)
        finally:
            self.stop()

        return 0

    def stop(self) -> None:
        """Stop monitor threads and flush shutdown logs."""
        if not self.stop_event.is_set():
            self.stop_event.set()

        print("[INFO] Stopping PrintEzy PrinterService")
        for monitor in (self.status_monitor, self.queue_monitor):
            if monitor and monitor.is_alive():
                monitor.join(timeout=10)

        self.logger.info("Application stop")
        print("[INFO] PrintEzy PrinterService stopped")

    def _select_printer(self) -> Optional[str]:
        """Detect printers and select the configured or Windows default printer."""
        printers = self.printer_manager.get_installed_printers()
        default_printer = self.printer_manager.get_default_printer()

        for printer in printers:
            marker = "default" if printer.is_default else "installed"
            print(f"[INFO] Printer detected: {printer.name} ({marker})")
            self.logger.info(
                "Printer detected",
                extra={
                    "printer_name": printer.name,
                    "driver_name": printer.driver_name,
                    "port_name": printer.port_name,
                    "status": printer.status,
                    "connected": printer.connected,
                    "usb_present": printer.usb_present,
                    "wmi_status": printer.wmi_status,
                    "work_offline": printer.work_offline,
                    "is_default": printer.is_default,
                },
            )

        configured = self.config.default_printer.strip()
        if configured:
            matching = next((printer for printer in printers if printer.name == configured), None)
            if matching:
                print(f"[INFO] Selected configured printer: {configured}")
                return configured
            self.logger.warning("Configured printer is not installed: %s", configured)
            print(f"[WARNING] Configured printer not found: {configured}")

        if default_printer:
            print(f"[INFO] Selected Windows default printer: {default_printer}")
            return default_printer

        if printers:
            fallback = printers[0].name
            self.logger.warning("No default printer found. Falling back to: %s", fallback)
            print(f"[WARNING] No default printer found. Using: {fallback}")
            return fallback

        return None

    def _install_signal_handlers(self) -> None:
        """Register graceful shutdown handlers where supported."""

        def request_stop(signum: int, _frame: object) -> None:
            self.logger.info("Stop signal received: %s", signum)
            self.stop_event.set()

        signal.signal(signal.SIGINT, request_stop)
        signal.signal(signal.SIGTERM, request_stop)

    def run_diagnostics(self) -> int:
        """Print raw spooler, Win32_Printer, and Win32_PnPEntity data."""
        diagnostics = self.printer_manager.get_diagnostics()
        print(json.dumps(diagnostics, indent=2, sort_keys=True, default=str))
        return 0


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PrintEzy Windows PrinterService")
    parser.add_argument(
        "--diagnostics",
        action="store_true",
        help="print raw win32print, Win32_Printer, and Win32_PnPEntity data",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    sys.exit(PrinterService().run(diagnostics=args.diagnostics))
