"""Read-only data service for the local banking operations dashboard."""

from collections import Counter
from typing import Any

from src.monitoring.operational_report import OperationalMonitoringReport


class DashboardService:
    """Load and summarize operational data without changing source records."""

    def __init__(
        self,
        report_builder: OperationalMonitoringReport | None = None,
    ) -> None:
        self.report_builder = report_builder or OperationalMonitoringReport()

    @staticmethod
    def _records(report: dict[str, Any], section: str) -> list[dict[str, Any]]:
        """Return dictionary records for a report section."""
        records = report.get("records", {}).get(section, [])
        return [record for record in records if isinstance(record, dict)]

    @staticmethod
    def _count(records: list[dict[str, Any]], field: str) -> dict[str, int]:
        """Count non-empty values for a record field."""
        return dict(
            sorted(
                Counter(
                    str(record.get(field, "UNKNOWN") or "UNKNOWN").upper() for record in records
                ).items()
            )
        )

    @staticmethod
    def _sort_recent(
        records: list[dict[str, Any]],
        timestamp_field: str,
    ) -> list[dict[str, Any]]:
        """Return records newest first using ISO timestamp strings."""
        return sorted(
            records,
            key=lambda record: str(record.get(timestamp_field) or ""),
            reverse=True,
        )

    def load_dashboard_data(self) -> dict[str, Any]:
        """Build a read-only dashboard snapshot from existing operational services."""
        report = self.report_builder.build_report()

        incidents = self._records(report, "incidents")
        repairs = self._records(report, "repairs")
        workflows = self._records(report, "workflows")
        notifications = self._records(report, "notifications")
        events = self._records(report, "events")
        metrics = self._records(report, "metrics")

        open_incidents = [
            incident for incident in incidents if str(incident.get("status", "")).upper() == "OPEN"
        ]

        investigating_incidents = [
            incident
            for incident in incidents
            if str(incident.get("status", "")).upper() == "INVESTIGATING"
        ]

        unresolved_incidents = [
            incident
            for incident in incidents
            if str(incident.get("status", "")).upper() not in {"RESOLVED", "CLOSED"}
        ]

        approval_required = [
            repair
            for repair in repairs
            if repair.get("requires_approval", False)
            and str(repair.get("status", "")).upper() not in {"APPLIED", "REJECTED"}
        ]

        critical_incidents = [
            incident
            for incident in incidents
            if str(incident.get("severity", "")).upper() == "CRITICAL"
        ]

        return {
            "report_id": report.get("report_id"),
            "generated_at": report.get("generated_at"),
            "summary": {
                "total_incidents": len(incidents),
                "open_incidents": len(open_incidents),
                "investigating_incidents": len(investigating_incidents),
                "unresolved_incidents": len(unresolved_incidents),
                "critical_incidents": len(critical_incidents),
                "total_affected_rows": sum(
                    int(incident.get("affected_rows", 0) or 0) for incident in incidents
                ),
                "total_repairs": len(repairs),
                "approval_required": len(approval_required),
                "approved_repairs": sum(
                    str(repair.get("status", "")).upper() == "APPROVED" for repair in repairs
                ),
                "applied_repairs": sum(
                    str(repair.get("status", "")).upper() == "APPLIED" for repair in repairs
                ),
                "total_workflows": len(workflows),
                "completed_workflows": sum(
                    str(workflow.get("status", "")).upper() == "COMPLETED" for workflow in workflows
                ),
                "waiting_workflows": sum(
                    str(workflow.get("status", "")).upper() == "WAITING_FOR_APPROVAL"
                    for workflow in workflows
                ),
                "failed_workflows": sum(
                    str(workflow.get("status", "")).upper() == "FAILED" for workflow in workflows
                ),
                "total_notifications": len(notifications),
                "total_operational_events": len(events),
                "total_metric_points": len(metrics),
            },
            "breakdowns": {
                "incidents_by_severity": self._count(incidents, "severity"),
                "incidents_by_status": self._count(incidents, "status"),
                "incidents_by_dataset": self._count(incidents, "dataset_name"),
                "repairs_by_status": self._count(repairs, "status"),
                "repairs_by_risk": self._count(repairs, "risk_level"),
                "workflows_by_status": self._count(workflows, "status"),
            },
            "incidents": self._sort_recent(incidents, "detected_at"),
            "repairs": self._sort_recent(repairs, "created_at"),
            "workflows": self._sort_recent(workflows, "updated_at"),
            "notifications": notifications,
            "events": events,
            "metrics": metrics,
            "persistence_reconciliation": report.get("persistence_reconciliation"),
            "source_counts": report.get("source_counts", {}),
            "report": report,
        }
