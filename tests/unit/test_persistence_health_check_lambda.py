"""Tests for the scheduled persistence health-check Lambda handler."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from config.settings import Settings
from src.monitoring.persistence_health_check_lambda import (
    PersistenceHealthCheckLambdaError,
    PersistenceHealthCheckLambdaHandler,
)


@pytest.fixture
def aws_settings():
    """Provide AWS-mode settings without requiring AWS credentials."""
    return replace(
        Settings.from_env(),
        app_env="aws",
        s3_bucket_name="test-banking-bucket",
        dynamodb_workflow_table="test-workflows",
        dynamodb_repair_table="test-repairs",
        s3_recovery_document_prefix="banking-recovery",
    )


@pytest.fixture
def clean_report():
    return {
        "report_id": "PRR-ABC123DEF456",
        "report_type": "PERSISTENCE_RECONCILIATION",
        "status": "CLEAN",
        "read_only": True,
        "summary": {
            "repository_count": 2,
            "scanned_metadata_count": 10,
            "valid_metadata_count": 10,
            "scanned_s3_object_count": 10,
            "recognized_s3_document_count": 10,
            "orphan_document_count": 0,
            "missing_document_count": 0,
            "malformed_object_key_count": 0,
            "duplicate_document_reference_count": 0,
            "error_count": 0,
            "issue_count": 0,
        },
    }


@pytest.fixture
def dependencies(clean_report):
    service = Mock()
    service.run.return_value = clean_report

    document_store = Mock()
    document_store.save.return_value = (
        "banking-recovery/persistence-health-checks/PRR-ABC123DEF456.json"
    )

    return service, document_store


def test_handler_saves_clean_report_to_document_store(
    aws_settings,
    dependencies,
    clean_report,
):
    service, document_store = dependencies

    handler = PersistenceHealthCheckLambdaHandler(
        service=service,
        document_store=document_store,
        settings=aws_settings,
    )

    result = handler.handle({"source": "aws.events"})

    assert result["status"] == "CLEAN"
    assert result["report_id"] == clean_report["report_id"]
    assert result["read_only"] is True

    service.run.assert_called_once_with()
    document_store.save.assert_called_once_with(
        clean_report["report_id"],
        clean_report,
    )


@pytest.mark.parametrize(
    "status",
    ["ISSUES_FOUND", "RECONCILIATION_ERROR"],
)
def test_handler_persists_non_clean_reports_and_returns_status(
    aws_settings,
    dependencies,
    clean_report,
    status,
    caplog,
):
    service, document_store = dependencies
    clean_report["status"] = status

    handler = PersistenceHealthCheckLambdaHandler(
        service=service,
        document_store=document_store,
        settings=aws_settings,
    )

    result = handler.handle({"source": "aws.events"})

    assert result["status"] == status
    document_store.save.assert_called_once()
    assert "completed with status" in caplog.text


def test_handler_rejects_non_dictionary_event(
    aws_settings,
    dependencies,
):
    service, document_store = dependencies

    handler = PersistenceHealthCheckLambdaHandler(
        service=service,
        document_store=document_store,
        settings=aws_settings,
    )

    with pytest.raises(ValueError, match="event must be a dictionary"):
        handler.handle(None)

    service.run.assert_not_called()
    document_store.save.assert_not_called()


def test_handler_wraps_service_failure(
    aws_settings,
    dependencies,
):
    service, document_store = dependencies
    service.run.side_effect = RuntimeError("DynamoDB unavailable")

    handler = PersistenceHealthCheckLambdaHandler(
        service=service,
        document_store=document_store,
        settings=aws_settings,
    )

    with pytest.raises(
        PersistenceHealthCheckLambdaError,
        match="Unable to execute",
    ):
        handler.handle({})

    document_store.save.assert_not_called()


@pytest.mark.parametrize(
    "invalid_report",
    [
        None,
        {},
        {"report_id": "", "status": "CLEAN", "read_only": True, "summary": {}},
        {
            "report_id": "PRR-123",
            "status": "UNKNOWN",
            "read_only": True,
            "summary": {},
        },
        {
            "report_id": "PRR-123",
            "status": "CLEAN",
            "read_only": False,
            "summary": {},
        },
        {
            "report_id": "PRR-123",
            "status": "CLEAN",
            "read_only": True,
            "summary": None,
        },
    ],
)
def test_handler_rejects_invalid_report(
    aws_settings,
    dependencies,
    invalid_report,
):
    service, document_store = dependencies
    service.run.return_value = invalid_report

    handler = PersistenceHealthCheckLambdaHandler(
        service=service,
        document_store=document_store,
        settings=aws_settings,
    )

    with pytest.raises(PersistenceHealthCheckLambdaError):
        handler.handle({})

    document_store.save.assert_not_called()


def test_handler_wraps_s3_persistence_failure(
    aws_settings,
    dependencies,
):
    service, document_store = dependencies
    document_store.save.side_effect = RuntimeError("S3 unavailable")

    handler = PersistenceHealthCheckLambdaHandler(
        service=service,
        document_store=document_store,
        settings=aws_settings,
    )

    with pytest.raises(
        PersistenceHealthCheckLambdaError,
        match="Unable to persist",
    ):
        handler.handle({})

    document_store.save.assert_called_once()


def test_handler_rejects_local_environment(
    dependencies,
):
    service, document_store = dependencies
    settings = replace(Settings.from_env(), app_env="local")

    with pytest.raises(ValueError, match="APP_ENV=aws"):
        PersistenceHealthCheckLambdaHandler(
            service=service,
            document_store=document_store,
            settings=settings,
        )


@pytest.mark.parametrize(
    "field",
    [
        "s3_bucket_name",
        "dynamodb_workflow_table",
        "dynamodb_repair_table",
    ],
)
def test_handler_requires_aws_resource_configuration(
    aws_settings,
    dependencies,
    field,
):
    service, document_store = dependencies
    settings = replace(aws_settings, **{field: None})

    with pytest.raises(ValueError):
        PersistenceHealthCheckLambdaHandler(
            service=service,
            document_store=document_store,
            settings=settings,
        )


def test_handler_rejects_invalid_document_store(
    aws_settings,
    clean_report,
):
    service = Mock()
    service.run.return_value = clean_report

    with pytest.raises(TypeError, match="save method"):
        PersistenceHealthCheckLambdaHandler(
            service=service,
            document_store=object(),
            settings=aws_settings,
        )


def test_handler_rejects_invalid_s3_key(
    aws_settings,
    dependencies,
):
    service, document_store = dependencies
    document_store.save.return_value = ""

    handler = PersistenceHealthCheckLambdaHandler(
        service=service,
        document_store=document_store,
        settings=aws_settings,
    )

    with pytest.raises(
        PersistenceHealthCheckLambdaError,
        match="invalid S3 object key",
    ):
        handler.handle({})
