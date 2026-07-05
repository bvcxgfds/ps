"""Windows Print Spooler access layer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from logging import Logger
from typing import Any

import pywintypes
import win32print

from hardware_monitor import HardwareMonitor, WmiPrinterInfo
from utils import decode_job_status, decode_printer_status, safe_get


@dataclass(frozen=True)
class PrinterInfo:
    """Merged printer information from spooler, WMI, and Plug and Play."""

    name: str
    driver: str
    port: str
    installed: bool
    connected: bool
    default: bool
    spooler_status: str
    wmi_status: str
    printer_status: int | None
    work_offline: bool | None
    error_state: int | None
    availability: int | None
    detected_error: str
    usb_present: bool | None
    attributes: int
    final_state: str
    default_printer: str
    driver_name: str
    port_name: str
    status: str
    is_default: bool


@dataclass(frozen=True)
class PrintJobInfo:
    """Snapshot of one Windows spooler print job."""

    job_id: int
    document_name: str
    owner: str
    pages: int
    submitted_time: datetime | None
    printer_name: str
    current_status: str
    raw_status: int


class PrinterManager:
    """Combines Windows spooler, WMI, and PnP data for printer state."""

    def __init__(self, logger: Logger) -> None:
        self.logger = logger
        self.hardware_monitor = HardwareMonitor(logger)

    def get_default_printer(self) -> str:
        """Return the Windows default printer name, or an empty string."""
        try:
            return win32print.GetDefaultPrinter()
        except pywintypes.error as exc:
            self.logger.error("Unable to read default printer: %s", exc, exc_info=True)
            print(f"[ERROR] Default printer unavailable: {exc}")
            return ""

    def get_installed_printers(self) -> list[PrinterInfo]:
        """Return all local and network printers visible to the current user."""
        default_printer = self.get_default_printer()
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS

        try:
            raw_printers = win32print.EnumPrinters(flags, None, 2)
        except pywintypes.error as exc:
            self.logger.error("Printer detection failed: %s", exc, exc_info=True)
            print(f"[ERROR] Printer detection failed: {exc}")
            return []

        printers: list[PrinterInfo] = []
        wmi_printers = self.hardware_monitor.get_wmi_printers()
        usb_devices = self.hardware_monitor.get_usb_devices()
        for raw in raw_printers:
            name = safe_get(raw, "pPrinterName", "")
            if not name:
                continue
            printers.append(self._build_printer_info(raw, default_printer, wmi_printers, usb_devices))
        return printers

    def get_printer_status(self, printer_name: str) -> str:
        """Return the merged current status for one printer."""
        info = self.get_printer_info(printer_name)
        return info.status if info else "NOT_INSTALLED"

    def get_printer_info(self, printer_name: str) -> PrinterInfo | None:
        """Return merged state for one printer by name."""
        default_printer = self.get_default_printer()
        wmi_printers = self.hardware_monitor.get_wmi_printers()
        usb_devices = self.hardware_monitor.get_usb_devices()
        handle = None
        try:
            handle = win32print.OpenPrinter(printer_name)
            raw = win32print.GetPrinter(handle, 2)
            return self._build_printer_info(raw, default_printer, wmi_printers, usb_devices)
        except pywintypes.error as exc:
            self.logger.error("Printer unavailable: %s: %s", printer_name, exc, exc_info=True)
            print(f"[ERROR] Printer unavailable: {printer_name}")
            return None
        finally:
            if handle:
                win32print.ClosePrinter(handle)

    def get_queue_jobs(self, printer_name: str) -> dict[int, PrintJobInfo]:
        """Return the current queue state keyed by Windows JobId."""
        handle = None
        try:
            handle = win32print.OpenPrinter(printer_name)
            raw_jobs = win32print.EnumJobs(handle, 0, -1, 1)
        except pywintypes.error as exc:
            self.logger.error("Queue read failed for %s: %s", printer_name, exc, exc_info=True)
            print("[ERROR] Queue Read Failed")
            return {}
        finally:
            if handle:
                win32print.ClosePrinter(handle)

        jobs: dict[int, PrintJobInfo] = {}
        for raw in raw_jobs:
            job_id = int(safe_get(raw, "JobId", 0) or 0)
            if not job_id:
                continue
            raw_status = int(safe_get(raw, "Status", 0) or 0)
            jobs[job_id] = PrintJobInfo(
                job_id=job_id,
                document_name=safe_get(raw, "pDocument", ""),
                owner=safe_get(raw, "pUserName", ""),
                pages=int(safe_get(raw, "TotalPages", 0) or 0),
                submitted_time=_normalize_submitted_time(safe_get(raw, "Submitted")),
                printer_name=printer_name,
                current_status=decode_job_status(raw_status),
                raw_status=raw_status,
            )
        return jobs

    def get_diagnostics(self) -> dict[str, Any]:
        """Return raw spooler, Win32_Printer, and Win32_PnPEntity information."""
        diagnostics: dict[str, Any] = {
            "win32print_getprinter": [],
            **self.hardware_monitor.get_diagnostics(),
        }
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        try:
            raw_printers = win32print.EnumPrinters(flags, None, 2)
        except pywintypes.error as exc:
            self.logger.error("Diagnostics printer enumeration failed: %s", exc, exc_info=True)
            raw_printers = []

        for raw in raw_printers:
            name = safe_get(raw, "pPrinterName", "")
            handle = None
            try:
                handle = win32print.OpenPrinter(name)
                diagnostics["win32print_getprinter"].append(_clean_spooler_dict(win32print.GetPrinter(handle, 2)))
            except pywintypes.error as exc:
                diagnostics["win32print_getprinter"].append({"pPrinterName": name, "error": str(exc)})
            finally:
                if handle:
                    win32print.ClosePrinter(handle)
        return diagnostics

    def _build_printer_info(
        self,
        raw: dict[str, Any],
        default_printer: str,
        wmi_printers: dict[str, WmiPrinterInfo],
        usb_devices: list[Any],
    ) -> PrinterInfo:
        name = safe_get(raw, "pPrinterName", "")
        driver = safe_get(raw, "pDriverName", "")
        port = safe_get(raw, "pPortName", "")
        status_code = int(safe_get(raw, "Status", 0) or 0)
        attributes = int(safe_get(raw, "Attributes", 0) or 0)
        wmi_info = wmi_printers.get(name)
        usb_present = self.hardware_monitor.is_usb_present(name, driver, port, usb_devices)
        final_state = _determine_final_state(status_code, attributes, wmi_info, usb_present)
        return PrinterInfo(
            name=name,
            driver=driver,
            port=port,
            installed=True,
            connected=usb_present is not False,
            default=name == default_printer or bool(wmi_info.default if wmi_info else False),
            spooler_status=decode_printer_status(status_code),
            wmi_status=_decode_wmi_status(wmi_info),
            printer_status=wmi_info.printer_status if wmi_info else None,
            work_offline=wmi_info.work_offline if wmi_info else None,
            error_state=wmi_info.detected_error_state if wmi_info else None,
            availability=wmi_info.availability if wmi_info else None,
            detected_error=_decode_detected_error(wmi_info.detected_error_state if wmi_info else None),
            usb_present=usb_present,
            attributes=attributes,
            final_state=final_state,
            default_printer=default_printer,
            driver_name=driver,
            port_name=port,
            status=final_state,
            is_default=name == default_printer,
        )


def _normalize_submitted_time(value: Any) -> datetime | None:
    """Normalize pywin32 submitted time values across drivers and Python builds."""
    if isinstance(value, datetime):
        return value
    return None


def _determine_final_state(
    spooler_status: int,
    attributes: int,
    wmi_info: WmiPrinterInfo | None,
    usb_present: bool | None,
) -> str:
    if usb_present is False:
        return "DISCONNECTED"
    if wmi_info and wmi_info.work_offline is True:
        return "OFFLINE"
    if spooler_status & 0x00000010 or _wmi_error_is(wmi_info, 4):
        return "PAPER_OUT"
    if spooler_status & 0x00000008 or _wmi_error_is(wmi_info, 8):
        return "PAPER_JAM"
    if spooler_status & 0x00000400 or (wmi_info and wmi_info.printer_status == 4):
        return "PRINTING"
    if spooler_status & 0x00000200 or (wmi_info and wmi_info.printer_status == 5):
        return "BUSY"
    if spooler_status & 0x00000001 or attributes & 0x00000001:
        return "PAUSED"
    if spooler_status & (0x00000002 | 0x00000040 | 0x00100000 | 0x00400000):
        return "ERROR"
    if wmi_info and wmi_info.detected_error_state not in (None, 0, 2):
        return "ERROR"
    if wmi_info and wmi_info.printer_status in (6, 7):
        return "ERROR"
    if wmi_info and wmi_info.availability in (7, 8, 21):
        return "ERROR"
    return "READY"


def _wmi_error_is(wmi_info: WmiPrinterInfo | None, value: int) -> bool:
    return bool(wmi_info and wmi_info.detected_error_state == value)


def _decode_wmi_status(wmi_info: WmiPrinterInfo | None) -> str:
    if not wmi_info:
        return "UNKNOWN"
    statuses = {
        1: "OTHER",
        2: "UNKNOWN",
        3: "IDLE",
        4: "PRINTING",
        5: "WARMUP",
        6: "STOPPED_PRINTING",
        7: "OFFLINE",
    }
    return statuses.get(wmi_info.printer_status or 0, "UNKNOWN")


def _decode_detected_error(value: int | None) -> str:
    errors = {
        0: "UNKNOWN",
        2: "NO_ERROR",
        3: "LOW_PAPER",
        4: "NO_PAPER",
        5: "LOW_TONER",
        6: "NO_TONER",
        7: "DOOR_OPEN",
        8: "JAMMED",
        9: "OFFLINE",
        10: "SERVICE_REQUESTED",
        11: "OUTPUT_BIN_FULL",
    }
    return errors.get(value, "UNKNOWN")


def _clean_spooler_dict(value: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(item, (str, int, float, bool)) or item is None:
            cleaned[key] = item
        elif isinstance(item, datetime):
            cleaned[key] = item.isoformat()
        else:
            cleaned[key] = str(item)
    return cleaned
