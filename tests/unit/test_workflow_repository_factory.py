"""Tests for local and AWS workflow repository selection."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.orchestration.dynamodb_workflow_repository import DynamoDBWorkflowRepository
from src.orchestration.workflow_repository import WorkflowRepository
from src.orchestration.workflow_repository_factory import create_workflow_repository
from src.storage.json_document_store import S3JsonDocumentStore
from src.storage.providers import S3StorageProvider


@pytest.fixture
def local_settings():
    return SimpleNamespace(
        app_env="local",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name=None,
        dynamodb_workflow_table=None,
        s3_recovery_document_prefix="banking-recovery",
    )


@pytest.fixture
def aws_settings():
    return SimpleNamespace(
        app_env="aws",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name="banking-recovery-test",
        dynamodb_workflow_table="banking-recovery-workflows",
        s3_recovery_document_prefix="banking-recovery",
    )


@pytest.fixture
def s3_provider():
    return S3StorageProvider(
        bucket_name="banking-recovery-test",
        region_name="ap-south-1",
        client=MagicMock(),
    )


def test_local_environment_creates_json_repository(local_settings):
    repository = create_workflow_repository(settings=local_settings)

    assert isinstance(repository, WorkflowRepository)
    assert not isinstance(repository, DynamoDBWorkflowRepository)


def test_local_environment_uses_existing_default_path(local_settings):
    repository = create_workflow_repository(settings=local_settings)

    assert repository.repository_path.name == "workflow_runs.json"
    assert repository.repository_path.parent.name == "workflows"


def test_aws_environment_requires_table_name(
    aws_settings,
    monkeypatch,
    s3_provider,
):
    aws_settings.dynamodb_workflow_table = None
    monkeypatch.delenv("DYNAMODB_WORKFLOW_TABLE", raising=False)

    with pytest.raises(ValueError, match="DYNAMODB_WORKFLOW_TABLE"):
        create_workflow_repository(
            settings=aws_settings,
            storage_provider=s3_provider,
        )


def test_aws_environment_requires_s3_bucket(aws_settings):
    aws_settings.s3_bucket_name = None

    with pytest.raises(ValueError, match="S3_BUCKET_NAME"):
        create_workflow_repository(
            settings=aws_settings,
            dynamodb_table=MagicMock(),
        )


def test_aws_environment_uses_injected_table_and_storage_provider(
    aws_settings,
    s3_provider,
):
    table = MagicMock()

    repository = create_workflow_repository(
        settings=aws_settings,
        dynamodb_table=table,
        storage_provider=s3_provider,
    )

    assert isinstance(repository, DynamoDBWorkflowRepository)
    assert repository.table is table
    assert isinstance(repository.document_store, S3JsonDocumentStore)
    assert repository.document_store.storage_provider is s3_provider
    assert repository.document_store.prefix == "banking-recovery"


def test_aws_environment_uses_injected_resource(
    aws_settings,
    s3_provider,
):
    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table

    repository = create_workflow_repository(
        settings=aws_settings,
        dynamodb_resource=resource,
        storage_provider=s3_provider,
    )

    resource.Table.assert_called_once_with("banking-recovery-workflows")
    assert isinstance(repository, DynamoDBWorkflowRepository)
    assert repository.table is table


def test_explicit_table_name_takes_precedence(
    aws_settings,
    s3_provider,
):
    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table

    repository = create_workflow_repository(
        settings=aws_settings,
        dynamodb_resource=resource,
        storage_provider=s3_provider,
        table_name="custom-workflow-table",
    )

    resource.Table.assert_called_once_with("custom-workflow-table")
    assert isinstance(repository, DynamoDBWorkflowRepository)


def test_aws_environment_uses_injected_document_store(
    aws_settings,
    s3_provider,
):
    table = MagicMock()
    document_store = S3JsonDocumentStore(
        storage_provider=s3_provider,
        prefix="custom-recovery-documents",
    )

    repository = create_workflow_repository(
        settings=aws_settings,
        dynamodb_table=table,
        document_store=document_store,
    )

    assert isinstance(repository, DynamoDBWorkflowRepository)
    assert repository.document_store is document_store


def test_aws_environment_rejects_non_s3_storage_provider(aws_settings):
    with pytest.raises(TypeError, match="S3StorageProvider"):
        create_workflow_repository(
            settings=aws_settings,
            dynamodb_table=MagicMock(),
            storage_provider=MagicMock(),
        )


def test_aws_environment_requires_s3_provider_when_document_store_missing(
    aws_settings,
):
    aws_settings.s3_bucket_name = None

    with pytest.raises(ValueError, match="S3_BUCKET_NAME"):
        create_workflow_repository(
            settings=aws_settings,
            dynamodb_table=MagicMock(),
        )


def test_unsupported_environment_is_rejected():
    settings = SimpleNamespace(app_env="invalid")

    with pytest.raises(ValueError, match="Unsupported"):
        create_workflow_repository(settings=settings)
