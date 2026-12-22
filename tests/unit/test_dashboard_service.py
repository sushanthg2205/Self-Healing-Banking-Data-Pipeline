"""Unit tests for the read-only banking operations dashboard service."""

from typing import Any

from src.dashboard.dashboard_service import DashboardService


class FakeReportBuilder:
    """Provide predictable operational report data for dashboard tests."""

    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report

    def build_report(self) -> dict[str, Any]:
        return self.report


def make_report() -> dict[str, Any]:
    """Create a representative operational report."""
    return {
        "report_id": "OMR-TEST-001",
        "generated_at": "2026-12-22T10:00:00+00:00",
        "summary": {},
        "source_counts": {},
        "breakdowns": {},
        "records": {
            "incidents": [
                {
                    "incident_id": "INC-001",
                    "dataset_name": "customers",
                    "severity": "CRITICAL",
                    "status": "OPEN",
                    "affected_rows": 3,
                    "detected_at": "2026-12-22T09:00:00+00:00",
                    "message": "Invalid customer reference.",
                },
                {
                    "incident_id": "INC-002",
                    "dataset_name": "payments",
                    "severity": "HIGH",
                    "status": "INVESTIGATING",
                    "affected_rows": 5,
                    "detected_at": "2026-12-22T09:30:00+00:00",
                    "message": "Payment reconciliation failed.",
                },
                {
                    "incident_id": "INC-003",
                    "dataset_name": "accounts",
                    "severity": "MEDIUM",
                    "status": "RESOLVED",
                    "affected_rows": 2,
                    "detected_at": "2026-12-22T08:00:00+00:00",
                    "message": "Account issue resolved.",
                },
            ],
            "repairs": [
                {
                    "repair_id": "REP-001",
                    "status": "DRAFT",
                    "risk_level": "HIGH",
                    "requires_approval": True,
                    "created_at": "2026-12-22T09:00:00+00:00",
                },
                {
                    "repair_id": "REP-002",
                    "status": "APPROVED",
                    "risk_level": "MEDIUM",
                    "requires_approval": True,
                    "created_at": "2026-12-22T09:30:00+00:00",
                },
                {
                    "repair_id": "REP-003",
                    "status": "APPLIED",
                    "risk_level": "LOW",
                    "requires_approval": True,
                    "created_at": "2026-12-22T08:00:00+00:00",
                },
            ],
            "workflows": [
                {
                    "workflow_id": "WF-001",
                    "status": "COMPLETED",
                    "current_stage": "COMPLETED",
                    "updated_at": "2026-12-22T09:00:00+00:00",
                },
                {
                    "workflow_id": "WF-002",
                    "status": "WAITING_FOR_APPROVAL",
                    "current_stage": "WAITING_FOR_APPROVAL",
                    "updated_at": "2026-12-22T09:30:00+00:00",
                },
                {
                    "workflow_id": "WF-003",
                    "status": "FAILED",
                    "current_stage": "INVESTIGATION",
                    "updated_at": "2026-12-22T08:00:00+00:00",
                },
            ],
            "notifications": [],
            "events": [],
            "metrics": [],
        },
    }


def test_dashboard_calculates_incident_statuses_correctly() -> None:
    service = DashboardService(FakeReportBuilder(make_report()))

    summary = service.load_dashboard_data()["summary"]

    assert summary["total_incidents"] == 3
    assert summary["open_incidents"] == 1
    assert summary["investigating_incidents"] == 1
    assert summary["unresolved_incidents"] == 2
    assert summary["critical_incidents"] == 1
    assert summary["total_affected_rows"] == 10


def test_dashboard_calculates_repair_approval_statuses() -> None:
    service = DashboardService(FakeReportBuilder(make_report()))

    summary = service.load_dashboard_data()["summary"]

    assert summary["total_repairs"] == 3
    assert summary["approval_required"] == 2
    assert summary["approved_repairs"] == 1
    assert summary["applied_repairs"] == 1


def test_dashboard_calculates_workflow_statuses() -> None:
    service = DashboardService(FakeReportBuilder(make_report()))

    summary = service.load_dashboard_data()["summary"]

    assert summary["total_workflows"] == 3
    assert summary["completed_workflows"] == 1
    assert summary["waiting_workflows"] == 1
    assert summary["failed_workflows"] == 1


def test_dashboard_sorts_incidents_newest_first() -> None:
    service = DashboardService(FakeReportBuilder(make_report()))

    incidents = service.load_dashboard_data()["incidents"]

    assert [item["incident_id"] for item in incidents] == [
        "INC-002",
        "INC-001",
        "INC-003",
    ]


def test_dashboard_builds_record_breakdowns() -> None:
    service = DashboardService(FakeReportBuilder(make_report()))

    breakdowns = service.load_dashboard_data()["breakdowns"]

    assert breakdowns["incidents_by_severity"] == {
        "CRITICAL": 1,
        "HIGH": 1,
        "MEDIUM": 1,
    }
    assert breakdowns["repairs_by_status"] == {
        "APPROVED": 1,
        "APPLIED": 1,
        "DRAFT": 1,
    }
    assert breakdowns["workflows_by_status"] == {
        "COMPLETED": 1,
        "FAILED": 1,
        "WAITING_FOR_APPROVAL": 1,
    }


def test_empty_report_returns_zero_counts() -> None:
    report = {
        "report_id": "OMR-EMPTY",
        "records": {
            "incidents": [],
            "repairs": [],
            "workflows": [],
            "notifications": [],
            "events": [],
            "metrics": [],
        },
    }

    service = DashboardService(FakeReportBuilder(report))

    data = service.load_dashboard_data()

    assert data["summary"]["total_incidents"] == 0
    assert data["summary"]["approval_required"] == 0
    assert data["summary"]["total_workflows"] == 0
    assert data["incidents"] == []
    assert data["repairs"] == []
    assert data["workflows"] == []


def test_dashboard_preserves_source_records_without_modifying_them() -> None:
    report = make_report()
    original_incidents = [dict(record) for record in report["records"]["incidents"]]

    service = DashboardService(FakeReportBuilder(report))
    service.load_dashboard_data()

    assert report["records"]["incidents"] == original_incidents
