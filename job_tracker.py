"""Stateful print job tracking."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from threading import RLock
from typing import Any

from printer_manager import PrintJobInfo


@dataclass
class TrackedJob:
    """Persistent record for a print job observed by the service."""

    job_id: int
    document_name: str
    owner: str
    pages: int
    submitted_time: datetime | None
    printer_name: str
    current_status: str

    def to_event_data(self) -> dict[str, Any]:
        """Convert the job to backend-friendly event data."""
        data = asdict(self)
        data["jobId"] = data.pop("job_id")
        data["documentName"] = data.pop("document_name")
        data["submittedTime"] = (
            self.submitted_time.isoformat() if self.submitted_time else None
        )
        data["printer"] = data.pop("printer_name")
        data["currentStatus"] = data.pop("current_status")
        return data


class JobTracker:
    """Maintains the latest known state of every observed JobId."""

    def __init__(self) -> None:
        self._jobs: dict[int, TrackedJob] = {}
        self._completed_jobs: set[int] = set()
        self._lock = RLock()

    def upsert(self, job: PrintJobInfo) -> TrackedJob:
        """Create or update a tracked job from a spooler snapshot."""
        tracked = TrackedJob(
            job_id=job.job_id,
            document_name=job.document_name,
            owner=job.owner,
            pages=job.pages,
            submitted_time=job.submitted_time,
            printer_name=job.printer_name,
            current_status=job.current_status,
        )
        with self._lock:
            self._jobs[job.job_id] = tracked
        return tracked

    def get(self, job_id: int) -> TrackedJob | None:
        """Return a tracked job by JobId."""
        with self._lock:
            return self._jobs.get(job_id)

    def mark_completed(self, job_id: int) -> bool:
        """Mark a job completed once. Returns False for duplicate completions."""
        with self._lock:
            if job_id in self._completed_jobs:
                return False
            self._completed_jobs.add(job_id)
            return True

    def snapshot(self) -> dict[int, TrackedJob]:
        """Return a copy of the tracked job dictionary."""
        with self._lock:
            return dict(self._jobs)
