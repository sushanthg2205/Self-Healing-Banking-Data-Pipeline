"""Tests for persistence health-check orchestration."""

from unittest.mock import Mock

import pytest

import src.monitoring.persistence_health_check as health_check_module
from src.monitoring.persistence_health_check import (
    PersistenceHealthCheckError,
    PersistenceHealthCheckService,
)


def make_reconciliation_report(repository_type, **overrides):
    """Build a valid reconciliation result for testing."""
    report = {
        "repository_type": repository_type,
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
        "consistency_note": "Test reconciliation.",
    }
    report.update(overrides)
    return report


class FakeReconciler:
    """Return a predefined reconciliation report."""

    def __init__(self, report):
        self.report = report
        self.call_count = 0

    def reconcile(self):
        self.call_count += 1
        return self.report


def test_run_builds_clean_combined_report(monkeypatch):
    """Both repositories are reconciled and combined into a clean report."""
    workflow_reconciler = FakeReconciler(make_reconciliation_report("workflow"))
    repair_reconciler = FakeReconciler(make_reconciliation_report("repair"))

    created_types = []

    def fake_factory(repository_type, **kwargs):
        created_types.append(repository_type)
        if repository_type == "workflow":
            return workflow_reconciler
        return repair_reconciler

    monkeypatch.setattr(
        health_check_module,
        "create_persistence_reconciler",
        fake_factory,
    )

    service = PersistenceHealthCheckService()
    result = service.run()

    assert created_types == ["workflow", "repair"]
    assert workflow_reconciler.call_count == 1
    assert repair_reconciler.call_count == 1
    assert result["report_type"] == "PERSISTENCE_RECONCILIATION"
    assert result["status"] == "CLEAN"
    assert result["read_only"] is True
    assert result["summary"]["repository_count"] == 2
    assert result["summary"]["scanned_metadata_count"] == 20


def test_run_reports_reconciliation_issues(monkeypatch):
    """Detected orphan documents produce an issues-found health status."""
    workflow_reconciler = FakeReconciler(
        make_reconciliation_report(
            "workflow",
            orphan_document_ids=["wfdoc-orphan-001"],
            is_clean=False,
        )
    )
    repair_reconciler = FakeReconciler(make_reconciliation_report("repair"))

    def fake_factory(repository_type, **kwargs):
        return workflow_reconciler if repository_type == "workflow" else repair_reconciler

    monkeypatch.setattr(
        health_check_module,
        "create_persistence_reconciler",
        fake_factory,
    )

    result = PersistenceHealthCheckService().run()

    assert result["status"] == "ISSUES_FOUND"
    assert result["summary"]["orphan_document_count"] == 1
    assert result["summary"]["issue_count"] == 1
    assert result["read_only"] is True


def test_run_passes_settings_and_injected_repositories(monkeypatch):
    """Configured settings and repository instances reach the factory."""
    settings = Mock(name="settings")
    workflow_repository = Mock(name="workflow_repository")
    repair_repository = Mock(name="repair_repository")

    calls = []

    workflow_reconciler = FakeReconciler(make_reconciliation_report("workflow"))
    repair_reconciler = FakeReconciler(make_reconciliation_report("repair"))

    def fake_factory(repository_type, **kwargs):
        calls.append((repository_type, kwargs))
        return workflow_reconciler if repository_type == "workflow" else repair_reconciler

    monkeypatch.setattr(
        health_check_module,
        "create_persistence_reconciler",
        fake_factory,
    )

    service = PersistenceHealthCheckService(
        settings=settings,
        workflow_repository=workflow_repository,
        repair_repository=repair_repository,
    )

    result = service.run()

    assert result["status"] == "CLEAN"
    assert len(calls) == 2

    assert calls[0][0] == "workflow"
    assert calls[0][1]["settings"] is settings
    assert calls[0][1]["repository"] is workflow_repository

    assert calls[1][0] == "repair"
    assert calls[1][1]["settings"] is settings
    assert calls[1][1]["repository"] is repair_repository


def test_run_wraps_factory_failure(monkeypatch):
    """Factory failures are exposed as health-check errors with causes."""

    def failing_factory(repository_type, **kwargs):
        raise RuntimeError("DynamoDB unavailable")

    monkeypatch.setattr(
        health_check_module,
        "create_persistence_reconciler",
        failing_factory,
    )

    service = PersistenceHealthCheckService()

    with pytest.raises(
        PersistenceHealthCheckError,
        match="Persistence health check failed",
    ) as exc_info:
        service.run()

    assert isinstance(exc_info.value.__cause__, RuntimeError)
    assert "DynamoDB unavailable" in str(exc_info.value.__cause__)


def test_run_wraps_reconciliation_failure(monkeypatch):
    """A reconciliation failure is reported without hiding its cause."""
    workflow_reconciler = FakeReconciler(make_reconciliation_report("workflow"))

    class FailingReconciler:
        def reconcile(self):
            raise RuntimeError("S3 listing failed")

    def fake_factory(repository_type, **kwargs):
        return workflow_reconciler if repository_type == "workflow" else FailingReconciler()

    monkeypatch.setattr(
        health_check_module,
        "create_persistence_reconciler",
        fake_factory,
    )

    with pytest.raises(
        PersistenceHealthCheckError,
        match="Persistence health check failed",
    ) as exc_info:
        PersistenceHealthCheckService().run()

    assert "S3 listing failed" in str(exc_info.value.__cause__)
