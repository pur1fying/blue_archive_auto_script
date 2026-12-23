"""One-off task wrapper for scanning all owned students and persisting a JSON status report."""

from __future__ import annotations

from core.student_status import ScanOptions, scan_all_students


def implement(self) -> bool:
    """Scan all owned students and persist the progression JSON status report."""
    report = scan_all_students(self, ScanOptions())
    self.last_student_status_report = report
    return True
