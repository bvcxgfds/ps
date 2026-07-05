"""Printer queue monitor thread."""

from __future__ import annotations

import threading
from logging import Logger

from backend import BackendClient
from job_tracker import JobTracker, TrackedJob
from printer_manager import PrintJobInfo, PrinterManager


JOB_STATUS_DELETED = 0x00000100
JOB_STATUS_ERROR = 0x00000002
JOB_STATUS_OFFLINE = 0x00000020
JOB_STATUS_PAPER_OUT = 0x00000040
JOB_STATUS_PRINTED = 0x00000080
JOB_STATUS_PRINTING = 0x00000010
JOB_STATUS_SPOOLING = 0x00000008


class QueueMonitor(threading.Thread):
    """Polls the selected printer queue and emits deduplicated job events."""

    def __init__(
        self,
        printer_name: str,
        printer_manager: PrinterManager,
        job_tracker: JobTracker,
        backend: BackendClient,
        logger: Logger,
        stop_event: threading.Event,
        interval_seconds: float,
    ) -> None:
        super().__init__(name="QueueMonitor", daemon=True)
        self.printer_name = printer_name
        self.printer_manager = printer_manager
        self.job_tracker = job_tracker
        self.backend = backend
        self.logger = logger
        self.stop_event = stop_event
        self.interval_seconds = interval_seconds
        self._previous_jobs: dict[int, PrintJobInfo] = {}
        self._reported_events: set[tuple[int, str]] = set()

    def run(self) -> None:
        """Monitor queue until shutdown is requested."""
        while not self.stop_event.is_set():
            try:
                current_jobs = self.printer_manager.get_queue_jobs(self.printer_name)
                self._process_queue_snapshot(current_jobs)
                self._previous_jobs = current_jobs
            except Exception as exc:
                self.logger.error("Queue monitor failed: %s", exc, exc_info=True)
                print(f"[ERROR] Queue monitor failed: {exc}")
            self.stop_event.wait(self.interval_seconds)

    def _process_queue_snapshot(self, current_jobs: dict[int, PrintJobInfo]) -> None:
        """Compare current and previous queue snapshots to produce events."""
        previous_ids = set(self._previous_jobs)
        current_ids = set(current_jobs)

        for job_id in current_ids - previous_ids:
            tracked = self.job_tracker.upsert(current_jobs[job_id])
            self._emit_once(job_id, "JOB_CREATED", "[INFO] Job Created", tracked)
            self._emit_status_event(current_jobs[job_id], tracked)

        for job_id in current_ids & previous_ids:
            previous = self._previous_jobs[job_id]
            current = current_jobs[job_id]
            tracked = self.job_tracker.upsert(current)
            self._detect_status_transitions(previous, current, tracked)

        for job_id in previous_ids - current_ids:
            tracked = self.job_tracker.get(job_id) or self.job_tracker.upsert(self._previous_jobs[job_id])
            if "Deleted" in tracked.current_status or "Deleting" in tracked.current_status:
                self._emit_once(job_id, "JOB_DELETED", "[INFO] Job Deleted", tracked)
            elif self.job_tracker.mark_completed(job_id):
                self._emit_once(job_id, "JOB_COMPLETED", "[INFO] Job Completed", tracked)
            self._emit_once(job_id, "JOB_REMOVED", "[INFO] Job Removed", tracked)

    def _detect_status_transitions(
        self,
        previous: PrintJobInfo,
        current: PrintJobInfo,
        tracked: TrackedJob,
    ) -> None:
        """Emit meaningful job events when Windows status flags change."""
        new_flags = current.raw_status & ~previous.raw_status
        job_id = current.job_id

        if current.current_status != previous.current_status:
            self._emit_status_event(current, tracked)

        if new_flags & JOB_STATUS_SPOOLING:
            self._emit_once(job_id, "JOB_SPOOLING", "[INFO] Job Spooling", tracked)

        if new_flags & JOB_STATUS_PRINTING:
            self._emit_once(job_id, "JOB_PRINTING", "[INFO] Job Printing", tracked)

        if new_flags & JOB_STATUS_PRINTED:
            self._emit_once(job_id, "JOB_COMPLETED", "[INFO] Job Completed", tracked)

        if new_flags & JOB_STATUS_DELETED:
            self._emit_once(job_id, "JOB_DELETED", "[INFO] Job Deleted", tracked)

        if new_flags & (JOB_STATUS_ERROR | JOB_STATUS_OFFLINE | JOB_STATUS_PAPER_OUT):
            self._emit_once(job_id, "JOB_ERROR", "[ERROR] Job Error", tracked)

        if "Deleting" in current.current_status and "Printed" not in current.current_status:
            self._emit_once(job_id, "JOB_CANCELLED", "[WARNING] Job Cancelled", tracked)

    def _emit_status_event(self, job: PrintJobInfo, tracked: TrackedJob) -> None:
        """Emit one stable event for the job's normalized status."""
        event_map = {
            "Queued": ("JOB_QUEUED", "[INFO] Job Queued"),
            "Spooling": ("JOB_SPOOLING", "[INFO] Job Spooling"),
            "Printing": ("JOB_PRINTING", "[INFO] Job Printing"),
            "Completed": ("JOB_COMPLETED", "[INFO] Job Completed"),
            "Deleted": ("JOB_DELETED", "[INFO] Job Deleted"),
            "Deleting": ("JOB_CANCELLED", "[WARNING] Job Cancelled"),
            "Error": ("JOB_ERROR", "[ERROR] Job Error"),
        }
        event = event_map.get(job.current_status)
        if event:
            self._emit_once(job.job_id, event[0], event[1], tracked)

    def _emit_once(
        self,
        job_id: int,
        event_type: str,
        console_message: str,
        tracked: TrackedJob,
    ) -> None:
        """Emit an event once for a JobId/event pair."""
        event_key = (job_id, event_type)
        if event_key in self._reported_events:
            return
        self._reported_events.add(event_key)

        data = tracked.to_event_data()
        self.logger.info("Queue event %s: %s", event_type, data)
        print(f"{console_message}: JobId={job_id}, Document={tracked.document_name}")
        self.backend.send_event(event_type, data)
