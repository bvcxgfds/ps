"""WMI and Plug and Play hardware detection for Windows printers."""

from __future__ import annotations

from dataclasses import dataclass
from logging import Logger
from typing import Any

import pythoncom
import win32com.client


@dataclass(frozen=True)
class WmiPrinterInfo:
    """Subset of Win32_Printer data used by the service."""

    name: str
    printer_status: int | None
    work_offline: bool | None
    extended_printer_status: int | None
    availability: int | None
    detected_error_state: int | None
    default: bool | None
    port_name: str
    raw: dict[str, Any]


@dataclass(frozen=True)
class UsbDeviceInfo:
    """Subset of Win32_PnPEntity data used to infer USB presence."""

    name: str
    device_id: str
    pnp_class: str
    status: str
    manufacturer: str
    service: str
    raw: dict[str, Any]


class HardwareMonitor:
    """Reads WMI printer and PnP state without relying on spooler Status alone."""

    PRINTER_FIELDS = (
        "Name",
        "PrinterStatus",
        "WorkOffline",
        "ExtendedPrinterStatus",
        "Availability",
        "DetectedErrorState",
        "Default",
        "PortName",
    )
    PNP_FIELDS = ("Name", "DeviceID", "PNPClass", "Status", "Manufacturer", "Service")

    def __init__(self, logger: Logger) -> None:
        self.logger = logger

    def get_wmi_printers(self) -> dict[str, WmiPrinterInfo]:
        """Return Win32_Printer rows keyed by printer name."""
        printers: dict[str, WmiPrinterInfo] = {}
        for raw in self._query("SELECT * FROM Win32_Printer"):
            name = str(raw.get("Name") or "")
            if not name:
                continue
            printers[name] = WmiPrinterInfo(
                name=name,
                printer_status=_to_int(raw.get("PrinterStatus")),
                work_offline=_to_bool(raw.get("WorkOffline")),
                extended_printer_status=_to_int(raw.get("ExtendedPrinterStatus")),
                availability=_to_int(raw.get("Availability")),
                detected_error_state=_to_int(raw.get("DetectedErrorState")),
                default=_to_bool(raw.get("Default")),
                port_name=str(raw.get("PortName") or ""),
                raw=raw,
            )
        return printers

    def get_usb_devices(self) -> list[UsbDeviceInfo]:
        """Return USB and printer-like Plug and Play devices."""
        where = (
            "WHERE DeviceID LIKE 'USB%' OR PNPClass = 'Printer' "
            "OR Service = 'usbprint'"
        )
        devices: list[UsbDeviceInfo] = []
        for raw in self._query(f"SELECT * FROM Win32_PnPEntity {where}"):
            devices.append(
                UsbDeviceInfo(
                    name=str(raw.get("Name") or ""),
                    device_id=str(raw.get("DeviceID") or ""),
                    pnp_class=str(raw.get("PNPClass") or ""),
                    status=str(raw.get("Status") or ""),
                    manufacturer=str(raw.get("Manufacturer") or ""),
                    service=str(raw.get("Service") or ""),
                    raw=raw,
                )
            )
        return devices

    def is_usb_present(
        self,
        printer_name: str,
        driver_name: str,
        port_name: str,
        devices: list[UsbDeviceInfo] | None = None,
    ) -> bool | None:
        """Infer whether a USB printer's underlying PnP device is currently present.

        Returns None for non-USB or unknown ports because network/file/virtual ports do
        not have a matching USB PnP device.
        """
        if not _looks_like_usb_port(port_name):
            return None

        candidates = devices if devices is not None else self.get_usb_devices()
        tokens = _printer_tokens(printer_name, driver_name)
        if not tokens:
            return any(device.service.lower() == "usbprint" for device in candidates)

        for device in candidates:
            haystack = " ".join(
                [device.name, device.device_id, device.manufacturer, device.service]
            ).lower()
            if device.service.lower() == "usbprint" and any(token in haystack for token in tokens):
                return True
            if device.pnp_class.lower() == "printer" and any(token in haystack for token in tokens):
                return True
        return False

    def get_diagnostics(self) -> dict[str, list[dict[str, Any]]]:
        """Return raw WMI data for diagnostic output."""
        return {
            "win32_printer": self._query("SELECT * FROM Win32_Printer"),
            "win32_pnpentity": self._query(
                "SELECT * FROM Win32_PnPEntity "
                "WHERE DeviceID LIKE 'USB%' OR PNPClass = 'Printer' OR Service = 'usbprint'"
            ),
        }

    def _query(self, query: str) -> list[dict[str, Any]]:
        """Run a WMI query and return plain dictionaries."""
        try:
            pythoncom.CoInitialize()
            service = win32com.client.Dispatch("WbemScripting.SWbemLocator").ConnectServer(
                ".", "root\\cimv2"
            )
            return [_wmi_object_to_dict(item) for item in service.ExecQuery(query)]
        except Exception as exc:
            self.logger.error("WMI query failed: %s: %s", query, exc, exc_info=True)
            return []
        finally:
            try:
                pythoncom.CoUninitialize()
            except pythoncom.com_error:
                pass


def _wmi_object_to_dict(item: Any) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for prop in item.Properties_:
        data[prop.Name] = _clean_wmi_value(prop.Value)
    return data


def _clean_wmi_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, tuple):
        return [_clean_wmi_value(item) for item in value]
    return str(value)


def _to_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _to_bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _looks_like_usb_port(port_name: str) -> bool:
    port = port_name.upper()
    return port.startswith("USB") or "USB" in port


def _printer_tokens(printer_name: str, driver_name: str) -> list[str]:
    ignored = {"series", "printer", "class", "driver", "usb"}
    words = f"{printer_name} {driver_name}".replace("(", " ").replace(")", " ").split()
    return [word.lower() for word in words if len(word) >= 3 and word.lower() not in ignored]
