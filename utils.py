"""Shared helpers for printer status and Windows spooler values."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


PRINTER_STATUS_FLAGS: dict[int, str] = {
    0x00000001: "Paused",
    0x00000002: "Error",
    0x00000004: "Pending Deletion",
    0x00000008: "Paper Jam",
    0x00000010: "Paper Out",
    0x00000020: "Manual Feed",
    0x00000040: "Paper Problem",
    0x00000080: "Offline",
    0x00000100: "IO Active",
    0x00000200: "Busy",
    0x00000400: "Printing",
    0x00000800: "Output Bin Full",
    0x00001000: "Not Available",
    0x00002000: "Waiting",
    0x00004000: "Processing",
    0x00008000: "Initializing",
    0x00010000: "Warming Up",
    0x00020000: "Toner Low",
    0x00040000: "No Toner",
    0x00080000: "Page Punt",
    0x00100000: "User Intervention",
    0x00200000: "Out Of Memory",
    0x00400000: "Door Open",
    0x00800000: "Server Unknown",
    0x01000000: "Power Save",
}

JOB_STATUS_FLAGS: dict[int, str] = {
    0x00000001: "Paused",
    0x00000002: "Error",
    0x00000004: "Deleting",
    0x00000008: "Spooling",
    0x00000010: "Printing",
    0x00000020: "Offline",
    0x00000040: "Paper Out",
    0x00000080: "Printed",
    0x00000100: "Deleted",
    0x00000200: "Blocked",
    0x00000400: "User Intervention",
    0x00000800: "Restarted",
    0x00001000: "Complete",
    0x00002000: "Retained",
    0x00004000: "Rendering Locally",
}


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(timezone.utc).isoformat()


def decode_printer_status(status_code: int) -> str:
    """Convert a Windows printer status bitmask to a user-facing status.

    A zero spooler status means Windows exposed no active status flags. It does
    not prove that the physical printer is ready or connected.
    """
    if not status_code:
        return "Unknown"

    priority = [
        (0x00000080, "Offline"),
        (0x00000002, "Error"),
        (0x00000010, "Paper Out"),
        (0x00000001, "Paused"),
        (0x00000400, "Printing"),
        (0x00000200, "Busy"),
    ]
    for flag, label in priority:
        if status_code & flag:
            return label
    return "Unknown"


def decode_job_status(status_code: int) -> str:
    """Convert a Windows job status bitmask to a stable status label."""
    if not status_code:
        return "Queued"
    priority = [
        (0x00000100, "Deleted"),
        (0x00000004, "Deleting"),
        (0x00000002, "Error"),
        (0x00000080, "Completed"),
        (0x00001000, "Completed"),
        (0x00000010, "Printing"),
        (0x00000008, "Spooling"),
        (0x00000001, "Paused"),
    ]
    for flag, label in priority:
        if status_code & flag:
            return label
    labels = [label for flag, label in JOB_STATUS_FLAGS.items() if status_code & flag]
    return ", ".join(labels) if labels else "Queued"


def safe_get(mapping: dict[str, Any], key: str, default: Any = None) -> Any:
    """Read a pywin32 dictionary value that may be absent on some drivers."""
    return mapping.get(key, default)
