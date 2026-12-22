"""Tests for read-only local JSON persistence reconciliation."""

import json

import pytest

from src.code_repair.repair_repository import RepairRepository
from src.orchestration.models import WorkflowStatus
from src.orchestration.workflow_repository import WorkflowRepository
from src.storage.local_json_reconciliation import LocalJsonReconciler


def valid_workflow(workflow_id="WF-001"):
    """Build a valid workflow record."""
    return {
        "workflow_id": workflow_id,
        "batch_id": "BATCH-001",
        "status": next(iter(WorkflowStatus)).value,
        "current_stage": "investigation",
        "incident_ids": ["INC-001"],
        "investigation_report": {},
        "proposals_report": {},
        "repair_ids": [],
        "stage_results": {},
        "error": None,
        "created_at": "2026-01-01T00:00:00+00:00",
        "started_at": None,
        "completed_at": None,
        "updated_at": "2026-01-01T00:00:00+00:00",
        "version": 1,
    }


def test_clean_workflow_repository(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflow_runs.json")
    repository.repository_path.write_text(
        json.dumps({"WF-001": valid_workflow()}),
        encoding="utf-8",
    )

    report = LocalJsonReconciler(repository, "workflow").reconcile()

    assert report["repository_type"] == "workflow"
    assert report["backend"] == "local_json"
    assert report["read_only"] is True
    assert report["scanned_metadata_count"] == 1
    assert report["valid_metadata_count"] == 1
    assert report["errors"] == []
    assert report["is_clean"] is True


def test_missing_workflow_repository_is_clean(tmp_path):
    repository = WorkflowRepository(tmp_path / "missing_workflows.json")

    report = LocalJsonReconciler(repository, "workflow").reconcile()

    assert report["scanned_metadata_count"] == 0
    assert report["valid_metadata_count"] == 0
    assert report["errors"] == []
    assert report["is_clean"] is True


def test_invalid_workflow_record_is_reported(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflow_runs.json")
    repository.repository_path.write_text(
        json.dumps({"WF-001": {"workflow_id": "WF-001"}}),
        encoding="utf-8",
    )

    report = LocalJsonReconciler(repository, "workflow").reconcile()

    assert report["scanned_metadata_count"] == 1
    assert report["valid_metadata_count"] == 0
    assert len(report["errors"]) == 1
    assert "missing fields" in report["errors"][0]
    assert report["is_clean"] is False


def test_workflow_id_mismatch_is_reported(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflow_runs.json")
    repository.repository_path.write_text(
        json.dumps({"WF-001": valid_workflow("WF-002")}),
        encoding="utf-8",
    )

    report = LocalJsonReconciler(repository, "workflow").reconcile()

    assert report["valid_metadata_count"] == 0
    assert any("ID mismatch" in error for error in report["errors"])
    assert report["is_clean"] is False


def test_malformed_workflow_json_is_reported(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflow_runs.json")
    repository.repository_path.write_text(
        '{"WF-001": invalid-json',
        encoding="utf-8",
    )

    report = LocalJsonReconciler(repository, "workflow").reconcile()

    assert report["scanned_metadata_count"] == 0
    assert len(report["errors"]) == 1
    assert "Unable to read workflow repository" in report["errors"][0]
    assert report["is_clean"] is False


def test_clean_repair_repository(tmp_path):
    repository = RepairRepository(tmp_path / "repair_repository.json")
    repository.repository_path.write_text(
        json.dumps(
            [
                {"repair_id": "REP-001", "version": 1, "status": "DRAFT"},
                {"repair_id": "REP-002", "version": 2, "status": "DRAFT"},
            ]
        ),
        encoding="utf-8",
    )

    report = LocalJsonReconciler(repository, "repair").reconcile()

    assert report["repository_type"] == "repair"
    assert report["backend"] == "local_json"
    assert report["read_only"] is True
    assert report["scanned_metadata_count"] == 2
    assert report["valid_metadata_count"] == 2
    assert report["errors"] == []
    assert report["is_clean"] is True


def test_missing_repair_repository_is_clean(tmp_path):
    repository = RepairRepository(tmp_path / "missing_repairs.json")

    report = LocalJsonReconciler(repository, "repair").reconcile()

    assert report["scanned_metadata_count"] == 0
    assert report["valid_metadata_count"] == 0
    assert report["errors"] == []
    assert report["is_clean"] is True


def test_duplicate_repair_ids_are_reported(tmp_path):
    repository = RepairRepository(tmp_path / "repair_repository.json")
    repository.repository_path.write_text(
        json.dumps(
            [
                {"repair_id": "REP-001", "version": 1},
                {"repair_id": "REP-001", "version": 2},
            ]
        ),
        encoding="utf-8",
    )

    report = LocalJsonReconciler(repository, "repair").reconcile()

    assert report["scanned_metadata_count"] == 2
    assert report["valid_metadata_count"] == 1
    assert any("Duplicate repair ID" in error for error in report["errors"])
    assert report["is_clean"] is False


def test_invalid_repair_version_is_reported(tmp_path):
    repository = RepairRepository(tmp_path / "repair_repository.json")
    repository.repository_path.write_text(
        json.dumps([{"repair_id": "REP-001", "version": -1}]),
        encoding="utf-8",
    )

    report = LocalJsonReconciler(repository, "repair").reconcile()

    assert report["valid_metadata_count"] == 0
    assert any("non-negative integer" in error for error in report["errors"])
    assert report["is_clean"] is False


def test_malformed_repair_json_is_reported(tmp_path):
    repository = RepairRepository(tmp_path / "repair_repository.json")
    repository.repository_path.write_text(
        "[invalid-json",
        encoding="utf-8",
    )

    report = LocalJsonReconciler(repository, "repair").reconcile()

    assert report["scanned_metadata_count"] == 0
    assert len(report["errors"]) == 1
    assert "Unable to read repair repository" in report["errors"][0]
    assert report["is_clean"] is False


def test_reconciliation_does_not_modify_repository_file(tmp_path):
    repository = RepairRepository(tmp_path / "repair_repository.json")
    original = json.dumps(
        [{"repair_id": "REP-001", "version": 1}],
        indent=2,
    )
    repository.repository_path.write_text(original, encoding="utf-8")

    LocalJsonReconciler(repository, "repair").reconcile()

    assert repository.repository_path.read_text(encoding="utf-8") == original


def test_wrong_repository_type_is_rejected(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflow_runs.json")

    with pytest.raises(ValueError, match="workflow or repair"):
        LocalJsonReconciler(repository, "unknown")


def test_wrong_repository_class_is_rejected(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflow_runs.json")

    with pytest.raises(TypeError, match="RepairRepository"):
        LocalJsonReconciler(repository, "repair")
