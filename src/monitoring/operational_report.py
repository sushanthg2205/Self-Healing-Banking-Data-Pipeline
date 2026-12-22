"""Generate consolidated operational monitoring reports."""

import json
import os
import uuid
from collections import Counter
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR
from src.code_repair.repair_repository import RepairRepository
from src.data_quality.incident_store import IncidentStore
from src.monitoring.event_logger import OperationalEventLogger
from src.monitoring.metrics_collector import MetricsCollector
from src.monitoring.notification_store import NotificationStore
from src.orchestration.workflow_repository import WorkflowRepository
from src.storage.persistence_reconciliation import S3DynamoDBReconciler
from src.storage.persistence_reconciliation_report import (
    PersistenceReconciliationReportBuilder,
)


def _json_safe(value: Any) -> Any:
    """Convert common Python values into JSON-compatible values."""
    if isinstance(value, Enum):
        return value.value

    if isinstance(value, (datetime, Path)):
        return value.isoformat() if isinstance(value, datetime) else str(value)

    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}

    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]

    return value


def _count_by(records: list[dict[str, Any]], field: str) -> dict[str, int]:
    """Count records by a field, using UNKNOWN when it is missing."""
    counts = Counter(str(record.get(field) or "UNKNOWN").upper() for record in records)
    return dict(sorted(counts.items()))


def _metric_summaries(
    metrics: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate metric records without mixing units or dimensions."""
    groups: dict[tuple[str, str, str], list[float]] = {}

    for metric in metrics:
        name = str(metric.get("metric_name", "UNKNOWN"))
        unit = str(metric.get("unit", "count"))
        dimensions = metric.get("dimensions") or {}

        dimensions_key = json.dumps(
            dimensions,
            sort_keys=True,
            default=str,
        )
        key = (name, unit, dimensions_key)

        value = metric.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Metric '{name}' contains a non-numeric value.")

        groups.setdefault(key, []).append(float(value))

    summaries = []

    for (name, unit, dimensions_key), values in sorted(groups.items()):
        summaries.append(
            {
                "metric_name": name,
                "unit": unit,
                "dimensions": json.loads(dimensions_key),
                "count": len(values),
                "total": sum(values),
                "average": sum(values) / len(values),
                "minimum": min(values),
                "maximum": max(values),
            }
        )

    return summaries


class OperationalMonitoringReport:
    """Collect operational records and produce a consolidated JSON report."""

    def __init__(
        self,
        incident_store: IncidentStore | None = None,
        repair_repository: RepairRepository | None = None,
        workflow_repository: WorkflowRepository | None = None,
        notification_store: NotificationStore | None = None,
        event_logger: OperationalEventLogger | None = None,
        metrics_collector: MetricsCollector | None = None,
        workflow_reconciler: S3DynamoDBReconciler | None = None,
        repair_reconciler: S3DynamoDBReconciler | None = None,
        reconciliation_report_builder: (PersistenceReconciliationReportBuilder | None) = None,
    ) -> None:
        if (workflow_reconciler is None) != (repair_reconciler is None):
            raise ValueError(
                "Both workflow_reconciler and repair_reconciler must be supplied together."
            )

        self.incident_store = incident_store if incident_store is not None else IncidentStore()
        self.repair_repository = (
            repair_repository if repair_repository is not None else RepairRepository()
        )
        self.workflow_repository = (
            workflow_repository if workflow_repository is not None else WorkflowRepository()
        )
        self.notification_store = (
            notification_store if notification_store is not None else NotificationStore()
        )
        self.event_logger = event_logger if event_logger is not None else OperationalEventLogger()
        self.metrics_collector = (
            metrics_collector if metrics_collector is not None else MetricsCollector()
        )

        self.workflow_reconciler = workflow_reconciler
        self.repair_reconciler = repair_reconciler
        self.reconciliation_report_builder = (
            reconciliation_report_builder
            if reconciliation_report_builder is not None
            else PersistenceReconciliationReportBuilder()
        )

    def _build_persistence_reconciliation(self) -> dict[str, Any] | None:
        """Build an optional combined persistence reconciliation report."""
        if self.workflow_reconciler is None or self.repair_reconciler is None:
            return None

        workflow_report = self.workflow_reconciler.reconcile()
        repair_report = self.repair_reconciler.reconcile()

        return self.reconciliation_report_builder.build_report(
            workflow_report,
            repair_report,
        )

    def build_report(self) -> dict[str, Any]:
        """Read all monitoring sources and build an in-memory report."""
        generated_at = datetime.now(UTC)

        incidents = self.incident_store.get_incidents()
        repairs = self.repair_repository.list_all()
        workflows = self.workflow_repository.list_all()
        notifications = self.notification_store.list_notifications()
        events = self.event_logger.read_events()
        metrics = self.metrics_collector.read_metrics()

        incident_statuses = _count_by(incidents, "status")
        repair_statuses = _count_by(repairs, "status")
        workflow_statuses = _count_by(workflows, "status")
        notification_statuses = _count_by(
            notifications,
            "delivery_status",
        )

        summary = {
            "total_incidents": len(incidents),
            "open_incidents": incident_statuses.get("OPEN", 0),
            "total_repairs": len(repairs),
            "draft_repairs": repair_statuses.get("DRAFT", 0),
            "total_workflows": len(workflows),
            "failed_workflows": workflow_statuses.get("FAILED", 0),
            "waiting_for_approval_workflows": workflow_statuses.get(
                "WAITING_FOR_APPROVAL",
                0,
            ),
            "completed_workflows": workflow_statuses.get("COMPLETED", 0),
            "total_notifications": len(notifications),
            "failed_notifications": notification_statuses.get("FAILED", 0),
            "total_operational_events": len(events),
            "total_metric_points": len(metrics),
        }

        report = {
            "report_id": f"OMR-{uuid.uuid4().hex[:12].upper()}",
            "generated_at": generated_at.isoformat(),
            "report_type": "OPERATIONAL_MONITORING",
            "summary": summary,
            "breakdowns": {
                "incidents": {
                    "by_status": incident_statuses,
                    "by_severity": _count_by(incidents, "severity"),
                    "by_dataset": _count_by(incidents, "dataset_name"),
                },
                "repairs": {
                    "by_status": repair_statuses,
                    "by_risk_level": _count_by(repairs, "risk_level"),
                },
                "workflows": {
                    "by_status": workflow_statuses,
                },
                "notifications": {
                    "by_delivery_status": notification_statuses,
                    "by_severity": _count_by(notifications, "severity"),
                    "by_type": _count_by(notifications, "notification_type"),
                },
                "events": {
                    "by_severity": _count_by(events, "severity"),
                    "by_event_type": _count_by(events, "event_type"),
                },
            },
            "metrics": {
                "total_metric_points": len(metrics),
                "aggregates": _metric_summaries(metrics),
            },
            "source_counts": {
                "incidents": len(incidents),
                "repairs": len(repairs),
                "workflows": len(workflows),
                "notifications": len(notifications),
                "events": len(events),
                "metrics": len(metrics),
            },
            "records": {
                "incidents": incidents,
                "repairs": repairs,
                "workflows": workflows,
                "notifications": notifications,
                "events": events,
                "metrics": metrics,
            },
        }

        reconciliation_report = self._build_persistence_reconciliation()

        if reconciliation_report is not None:
            report["persistence_reconciliation"] = reconciliation_report
            summary["persistence_reconciliation_status"] = reconciliation_report["status"]
            summary["persistence_reconciliation_issue_count"] = reconciliation_report["summary"][
                "issue_count"
            ]
            summary["persistence_reconciliation_error_count"] = reconciliation_report["summary"][
                "error_count"
            ]

        return _json_safe(report)

    def generate_report(
        self,
        output_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Build and persist a JSON operational monitoring report."""
        report = self.build_report()

        if output_path is None:
            timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            output_path = (
                RECOVERY_DATA_DIR
                / "monitoring"
                / "operational_reports"
                / f"operational_report_{timestamp}.json"
            )

        destination = Path(output_path)
        destination.parent.mkdir(parents=True, exist_ok=True)

        temporary_path = destination.with_suffix(destination.suffix + ".tmp")

        try:
            with temporary_path.open("w", encoding="utf-8") as file:
                json.dump(
                    report,
                    file,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())

            temporary_path.replace(destination)
        finally:
            if temporary_path.exists():
                temporary_path.unlink()

        report["output_path"] = str(destination.resolve())
        return report
