"""Tests for persistence reconciliation integration with operational monitoring."""

from copy import deepcopy

import pytest

from src.monitoring.operational_report import OperationalMonitoringReport


class EmptySources:
    """Provide empty monitoring sources for integration tests."""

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


class FakeReconciler:
    """Return a configured reconciliation result and track invocations."""

    def __init__(self, report):
        self.report = deepcopy(report)
        self.call_count = 0

    def reconcile(self):
        self.call_count += 1
        return deepcopy(self.report)


@pytest.fixture
def workflow_report():
    return {
        "repository_type": "workflow",
        "scanned_metadata_count": 10,
        "valid_metadata_count": 10,
        "scanned_s3_object_count": 10,
        "recognized_s3_document_count": 10,
        "orphan_document_ids": [],
        "missing_document_ids": [],
        "malformed_object_keys": [],
        "duplicate_document_references": {},
        "errors": [],
        "is_clean": True,
        "read_only": True,
        "consistency_note": "Workflow consistency note.",
    }


@pytest.fixture
def repair_report():
    return {
        "repository_type": "repair",
        "scanned_metadata_count": 5,
        "valid_metadata_count": 5,
        "scanned_s3_object_count": 5,
        "recognized_s3_document_count": 5,
        "orphan_document_ids": [],
        "missing_document_ids": [],
        "malformed_object_keys": [],
        "duplicate_document_references": {},
        "errors": [],
        "is_clean": True,
        "read_only": True,
        "consistency_note": "Repair consistency note.",
    }


def create_reporter(workflow_reconciler=None, repair_reconciler=None):
    source = EmptySources()

    return OperationalMonitoringReport(
        incident_store=source,
        repair_repository=source,
        workflow_repository=source,
        notification_store=source,
        event_logger=source,
        metrics_collector=source,
        workflow_reconciler=workflow_reconciler,
        repair_reconciler=repair_reconciler,
    )


def test_operational_report_includes_combined_reconciliation(
    workflow_report,
    repair_report,
):
    workflow_reconciler = FakeReconciler(workflow_report)
    repair_reconciler = FakeReconciler(repair_report)

    report = create_reporter(
        workflow_reconciler,
        repair_reconciler,
    ).build_report()

    assert report["persistence_reconciliation"]["status"] == "CLEAN"
    assert report["persistence_reconciliation"]["read_only"] is True
    assert report["summary"]["persistence_reconciliation_status"] == "CLEAN"
    assert report["summary"]["persistence_reconciliation_issue_count"] == 0
    assert report["summary"]["persistence_reconciliation_error_count"] == 0

    assert workflow_reconciler.call_count == 1
    assert repair_reconciler.call_count == 1


def test_operational_report_surfaces_reconciliation_issues(
    workflow_report,
    repair_report,
):
    workflow_report["orphan_document_ids"] = ["wfdoc-orphan-1"]
    workflow_report["is_clean"] = False

    report = create_reporter(
        FakeReconciler(workflow_report),
        FakeReconciler(repair_report),
    ).build_report()

    assert report["persistence_reconciliation"]["status"] == "ISSUES_FOUND"
    assert report["summary"]["persistence_reconciliation_status"] == "ISSUES_FOUND"
    assert report["summary"]["persistence_reconciliation_issue_count"] == 1


def test_operational_report_surfaces_reconciliation_errors(
    workflow_report,
    repair_report,
):
    workflow_report["errors"] = ["DynamoDB scan failed"]
    workflow_report["is_clean"] = False

    report = create_reporter(
        FakeReconciler(workflow_report),
        FakeReconciler(repair_report),
    ).build_report()

    assert report["persistence_reconciliation"]["status"] == "RECONCILIATION_ERROR"
    assert report["summary"]["persistence_reconciliation_error_count"] == 1


def test_operational_report_rejects_only_workflow_reconciler(
    workflow_report,
):
    with pytest.raises(ValueError, match="must be supplied together"):
        create_reporter(
            workflow_reconciler=FakeReconciler(workflow_report),
        )


def test_operational_report_rejects_only_repair_reconciler(
    repair_report,
):
    with pytest.raises(ValueError, match="must be supplied together"):
        create_reporter(
            repair_reconciler=FakeReconciler(repair_report),
        )


def test_operational_report_without_reconcilers_omits_reconciliation_section():
    report = create_reporter().build_report()

    assert "persistence_reconciliation" not in report
    assert "persistence_reconciliation_status" not in report["summary"]
    assert "persistence_reconciliation_issue_count" not in report["summary"]
    assert "persistence_reconciliation_error_count" not in report["summary"]


def test_operational_report_preserves_original_reconciliation_inputs(
    workflow_report,
    repair_report,
):
    workflow_before = deepcopy(workflow_report)
    repair_before = deepcopy(repair_report)

    create_reporter(
        FakeReconciler(workflow_report),
        FakeReconciler(repair_report),
    ).build_report()

    assert workflow_report == workflow_before
    assert repair_report == repair_before
