"""Tests for consolidated operational monitoring reports."""

import json

from src.monitoring.operational_report import (
    OperationalMonitoringReport,
)


class FakeIncidentStore:
    def get_incidents(self):
        return [
            {
                "incident_id": "INC-001",
                "status": "OPEN",
                "severity": "CRITICAL",
                "dataset_name": "customers",
            },
            {
                "incident_id": "INC-002",
                "status": "RESOLVED",
                "severity": "HIGH",
                "dataset_name": "accounts",
            },
        ]


class FakeRepairRepository:
    def list_all(self):
        return [
            {"repair_id": "REP-001", "status": "DRAFT", "risk_level": "HIGH"},
            {"repair_id": "REP-002", "status": "APPLIED", "risk_level": "MEDIUM"},
        ]


class FakeWorkflowRepository:
    def list_all(self):
        return [
            {"workflow_id": "WF-001", "status": "COMPLETED"},
            {"workflow_id": "WF-002", "status": "FAILED"},
            {"workflow_id": "WF-003", "status": "WAITING_FOR_APPROVAL"},
        ]


class FakeNotificationStore:
    def list_notifications(self):
        return [
            {
                "notification_id": "NOT-001",
                "delivery_status": "QUEUED",
                "severity": "HIGH",
                "notification_type": "INCIDENT",
            },
            {
                "notification_id": "NOT-002",
                "delivery_status": "FAILED",
                "severity": "CRITICAL",
                "notification_type": "WORKFLOW_FAILED",
            },
        ]


class FakeEventLogger:
    def read_events(self):
        return [
            {"event_id": "EVT-001", "severity": "ERROR", "event_type": "PIPELINE_FAILED"},
            {"event_id": "EVT-002", "severity": "INFO", "event_type": "PIPELINE_COMPLETED"},
        ]


class FakeMetricsCollector:
    def read_metrics(self):
        return [
            {
                "metric_name": "pipeline_duration",
                "value": 12.0,
                "unit": "seconds",
                "dimensions": {"stage": "bronze"},
            },
            {
                "metric_name": "pipeline_duration",
                "value": 18.0,
                "unit": "seconds",
                "dimensions": {"stage": "bronze"},
            },
            {
                "metric_name": "records_processed",
                "value": 100,
                "unit": "records",
                "dimensions": {"stage": "silver"},
            },
        ]


def create_reporter():
    return OperationalMonitoringReport(
        incident_store=FakeIncidentStore(),
        repair_repository=FakeRepairRepository(),
        workflow_repository=FakeWorkflowRepository(),
        notification_store=FakeNotificationStore(),
        event_logger=FakeEventLogger(),
        metrics_collector=FakeMetricsCollector(),
    )


def test_build_report_includes_all_six_sources():
    report = create_reporter().build_report()

    assert set(report["records"]) == {
        "incidents",
        "repairs",
        "workflows",
        "notifications",
        "events",
        "metrics",
    }


def test_report_calculates_summary_counts():
    report = create_reporter().build_report()

    assert report["summary"]["total_incidents"] == 2
    assert report["summary"]["open_incidents"] == 1
    assert report["summary"]["total_repairs"] == 2
    assert report["summary"]["draft_repairs"] == 1
    assert report["summary"]["total_workflows"] == 3
    assert report["summary"]["failed_workflows"] == 1
    assert report["summary"]["waiting_for_approval_workflows"] == 1
    assert report["summary"]["completed_workflows"] == 1
    assert report["summary"]["total_notifications"] == 2
    assert report["summary"]["failed_notifications"] == 1
    assert report["summary"]["total_operational_events"] == 2
    assert report["summary"]["total_metric_points"] == 3


def test_report_calculates_incident_and_repair_breakdowns():
    report = create_reporter().build_report()

    assert report["breakdowns"]["incidents"]["by_severity"] == {
        "CRITICAL": 1,
        "HIGH": 1,
    }
    assert report["breakdowns"]["repairs"]["by_status"] == {
        "APPLIED": 1,
        "DRAFT": 1,
    }


def test_report_calculates_workflow_and_notification_breakdowns():
    report = create_reporter().build_report()

    assert report["breakdowns"]["workflows"]["by_status"] == {
        "COMPLETED": 1,
        "FAILED": 1,
        "WAITING_FOR_APPROVAL": 1,
    }
    assert report["breakdowns"]["notifications"]["by_delivery_status"] == {
        "FAILED": 1,
        "QUEUED": 1,
    }


def test_metric_aggregates_preserve_units_and_dimensions():
    report = create_reporter().build_report()

    aggregates = report["metrics"]["aggregates"]
    duration = next(item for item in aggregates if item["metric_name"] == "pipeline_duration")

    assert duration["unit"] == "seconds"
    assert duration["dimensions"] == {"stage": "bronze"}
    assert duration["count"] == 2
    assert duration["total"] == 30.0
    assert duration["average"] == 15.0
    assert duration["minimum"] == 12.0
    assert duration["maximum"] == 18.0


def test_report_can_be_saved_as_valid_json(tmp_path):
    output_path = tmp_path / "reports" / "operational.json"

    report = create_reporter().generate_report(output_path)

    assert output_path.exists()
    assert report["output_path"] == str(output_path.resolve())

    saved_report = json.loads(output_path.read_text(encoding="utf-8"))

    assert saved_report["report_id"] == report["report_id"]
    assert saved_report["summary"]["total_incidents"] == 2


def test_report_supports_empty_sources():
    class EmptySource:
        def get_incidents(self):
            return []

        def list_all(self):
            return []

        def list_notifications(self):
            return []

        def read_events(self):
            return []

        def read_metrics(self):
            return []

    source = EmptySource()
    reporter = OperationalMonitoringReport(
        incident_store=source,
        repair_repository=source,
        workflow_repository=source,
        notification_store=source,
        event_logger=source,
        metrics_collector=source,
    )

    report = reporter.build_report()

    assert report["summary"]["total_incidents"] == 0
    assert report["summary"]["total_repairs"] == 0
    assert report["summary"]["total_workflows"] == 0
    assert report["summary"]["total_notifications"] == 0
    assert report["summary"]["total_operational_events"] == 0
    assert report["summary"]["total_metric_points"] == 0
    assert report["metrics"]["aggregates"] == []


def test_report_rejects_non_numeric_metric_values():
    class InvalidMetrics:
        def read_metrics(self):
            return [
                {
                    "metric_name": "invalid_metric",
                    "value": "not-a-number",
                    "unit": "count",
                    "dimensions": {},
                }
            ]

    class EmptySource:
        def get_incidents(self):
            return []

        def list_all(self):
            return []

        def list_notifications(self):
            return []

        def read_events(self):
            return []

    source = EmptySource()
    reporter = OperationalMonitoringReport(
        incident_store=source,
        repair_repository=source,
        workflow_repository=source,
        notification_store=source,
        event_logger=source,
        metrics_collector=InvalidMetrics(),
    )

    import pytest

    with pytest.raises(ValueError, match="non-numeric"):
        reporter.build_report()
