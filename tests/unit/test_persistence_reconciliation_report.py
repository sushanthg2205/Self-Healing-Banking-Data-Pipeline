"""Tests for persistence reconciliation reporting."""

from copy import deepcopy

import pytest

from src.storage.persistence_reconciliation_report import (
    PersistenceReconciliationReportBuilder,
    PersistenceReconciliationReportError,
)


@pytest.fixture
def clean_workflow_report():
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
def clean_repair_report():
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


@pytest.fixture
def builder():
    return PersistenceReconciliationReportBuilder()


def test_build_report_returns_clean_combined_report(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    report = builder.build_report(clean_workflow_report, clean_repair_report)

    assert report["report_type"] == "PERSISTENCE_RECONCILIATION"
    assert report["status"] == "CLEAN"
    assert report["read_only"] is True
    assert report["report_id"].startswith("PRR-")
    assert report["generated_at"]

    assert report["summary"] == {
        "repository_count": 2,
        "scanned_metadata_count": 15,
        "valid_metadata_count": 15,
        "scanned_s3_object_count": 15,
        "recognized_s3_document_count": 15,
        "orphan_document_count": 0,
        "missing_document_count": 0,
        "malformed_object_key_count": 0,
        "duplicate_document_reference_count": 0,
        "error_count": 0,
        "issue_count": 0,
    }


def test_build_report_preserves_repository_details(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    report = builder.build_report(clean_workflow_report, clean_repair_report)

    assert report["details"]["workflow"] == clean_workflow_report
    assert report["details"]["repair"] == clean_repair_report

    assert report["repositories"]["workflow"]["status"] == "CLEAN"
    assert report["repositories"]["repair"]["status"] == "CLEAN"


def test_build_report_counts_detected_persistence_issues(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    workflow = deepcopy(clean_workflow_report)
    workflow["orphan_document_ids"] = ["wfdoc-orphan-1"]
    workflow["missing_document_ids"] = ["wfdoc-missing-1"]
    workflow["malformed_object_keys"] = ["banking-recovery/nested/object.json"]
    workflow["duplicate_document_references"] = {"wfdoc-duplicate-1": 2}
    workflow["is_clean"] = False

    report = builder.build_report(workflow, clean_repair_report)

    assert report["status"] == "ISSUES_FOUND"
    assert report["summary"]["orphan_document_count"] == 1
    assert report["summary"]["missing_document_count"] == 1
    assert report["summary"]["malformed_object_key_count"] == 1
    assert report["summary"]["duplicate_document_reference_count"] == 1
    assert report["summary"]["issue_count"] == 4
    assert report["summary"]["error_count"] == 0


def test_build_report_detects_repair_repository_issues(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    repair = deepcopy(clean_repair_report)
    repair["orphan_document_ids"] = ["repdoc-orphan-1"]
    repair["is_clean"] = False

    report = builder.build_report(clean_workflow_report, repair)

    assert report["status"] == "ISSUES_FOUND"
    assert report["summary"]["orphan_document_count"] == 1
    assert report["repositories"]["repair"]["status"] == "ISSUES_FOUND"


def test_build_report_marks_incomplete_reconciliation_as_error(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    workflow = deepcopy(clean_workflow_report)
    workflow["errors"] = ["DynamoDB scan failed: TimeoutError"]
    workflow["is_clean"] = False

    report = builder.build_report(workflow, clean_repair_report)

    assert report["status"] == "RECONCILIATION_ERROR"
    assert report["repositories"]["workflow"]["status"] == "RECONCILIATION_ERROR"
    assert report["summary"]["error_count"] == 1


def test_build_report_prioritizes_errors_over_detected_issues(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    workflow = deepcopy(clean_workflow_report)
    workflow["orphan_document_ids"] = ["wfdoc-orphan-1"]
    workflow["errors"] = ["S3 object listing failed"]
    workflow["is_clean"] = False

    report = builder.build_report(workflow, clean_repair_report)

    assert report["status"] == "RECONCILIATION_ERROR"
    assert report["summary"]["issue_count"] == 1
    assert report["summary"]["error_count"] == 1


def test_build_report_rejects_wrong_repository_type(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    invalid_workflow = deepcopy(clean_workflow_report)
    invalid_workflow["repository_type"] = "repair"

    with pytest.raises(
        PersistenceReconciliationReportError,
        match="Expected a workflow",
    ):
        builder.build_report(invalid_workflow, clean_repair_report)


def test_build_report_rejects_non_read_only_input(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    invalid_workflow = deepcopy(clean_workflow_report)
    invalid_workflow["read_only"] = False

    with pytest.raises(
        PersistenceReconciliationReportError,
        match="must be read-only",
    ):
        builder.build_report(invalid_workflow, clean_repair_report)


def test_build_report_rejects_invalid_counts(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    invalid_workflow = deepcopy(clean_workflow_report)
    invalid_workflow["scanned_metadata_count"] = True

    with pytest.raises(
        PersistenceReconciliationReportError,
        match="invalid scanned_metadata_count",
    ):
        builder.build_report(invalid_workflow, clean_repair_report)


def test_build_report_rejects_invalid_issue_collections(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    invalid_workflow = deepcopy(clean_workflow_report)
    invalid_workflow["orphan_document_ids"] = "wfdoc-orphan"

    with pytest.raises(
        PersistenceReconciliationReportError,
        match="invalid orphan_document_ids",
    ):
        builder.build_report(invalid_workflow, clean_repair_report)


def test_build_report_rejects_invalid_duplicate_reference_counts(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    invalid_workflow = deepcopy(clean_workflow_report)
    invalid_workflow["duplicate_document_references"] = {"wfdoc-duplicate-1": 1}

    with pytest.raises(
        PersistenceReconciliationReportError,
        match="invalid duplicate_document_references",
    ):
        builder.build_report(invalid_workflow, clean_repair_report)


def test_build_report_rejects_invalid_error_collection(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    invalid_workflow = deepcopy(clean_workflow_report)
    invalid_workflow["errors"] = "scan failed"

    with pytest.raises(
        PersistenceReconciliationReportError,
        match="invalid errors",
    ):
        builder.build_report(invalid_workflow, clean_repair_report)


def test_build_report_rejects_non_dictionary_input(
    builder,
    clean_repair_report,
):
    with pytest.raises(
        PersistenceReconciliationReportError,
        match="must be a dictionary",
    ):
        builder.build_report([], clean_repair_report)


def test_build_report_does_not_mutate_input_reports(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    workflow_before = deepcopy(clean_workflow_report)
    repair_before = deepcopy(clean_repair_report)

    builder.build_report(clean_workflow_report, clean_repair_report)

    assert clean_workflow_report == workflow_before
    assert clean_repair_report == repair_before


def test_build_report_generates_unique_report_ids(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    first = builder.build_report(clean_workflow_report, clean_repair_report)
    second = builder.build_report(clean_workflow_report, clean_repair_report)

    assert first["report_id"] != second["report_id"]


def test_unclean_input_without_details_is_not_reported_as_clean(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    workflow = deepcopy(clean_workflow_report)
    workflow["is_clean"] = False

    report = builder.build_report(workflow, clean_repair_report)

    assert report["status"] == "ISSUES_FOUND"
    assert report["repositories"]["workflow"]["status"] == "ISSUES_FOUND"


def test_build_report_identifies_local_json_backend(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    workflow = deepcopy(clean_workflow_report)
    repair = deepcopy(clean_repair_report)

    workflow["backend"] = "local_json"
    repair["backend"] = "local_json"

    workflow["scanned_s3_object_count"] = 0
    workflow["recognized_s3_document_count"] = 0
    repair["scanned_s3_object_count"] = 0
    repair["recognized_s3_document_count"] = 0

    report = builder.build_report(workflow, repair)

    assert report["backend"] == "local_json"
    assert report["status"] == "CLEAN"
    assert report["repositories"]["workflow"]["backend"] == "local_json"
    assert report["repositories"]["repair"]["backend"] == "local_json"
    assert "No AWS S3 or DynamoDB resources were accessed" in report["consistency_note"]


def test_build_report_rejects_mixed_backends(
    builder,
    clean_workflow_report,
    clean_repair_report,
):
    workflow = deepcopy(clean_workflow_report)
    repair = deepcopy(clean_repair_report)

    workflow["backend"] = "local_json"
    repair["backend"] = "aws_s3_dynamodb"

    with pytest.raises(
        PersistenceReconciliationReportError,
        match="same persistence backend",
    ):
        builder.build_report(workflow, repair)
