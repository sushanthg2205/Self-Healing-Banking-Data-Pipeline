"""Tests for local and AWS repair repository selection."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.code_repair.dynamodb_repair_repository import DynamoDBRepairRepository
from src.code_repair.repair_repository import RepairRepository
from src.code_repair.repair_repository_factory import create_repair_repository
from src.storage.json_document_store import S3JsonDocumentStore
from src.storage.providers import S3StorageProvider


@pytest.fixture
def local_settings():
    return SimpleNamespace(
        app_env="local",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name=None,
        dynamodb_repair_table=None,
        s3_recovery_document_prefix="banking-recovery",
    )


@pytest.fixture
def aws_settings():
    return SimpleNamespace(
        app_env="aws",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name="banking-recovery-test",
        dynamodb_repair_table="banking-repair-proposals",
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
    repository = create_repair_repository(settings=local_settings)

    assert isinstance(repository, RepairRepository)
    assert not isinstance(repository, DynamoDBRepairRepository)


def test_local_environment_uses_existing_default_path(local_settings):
    repository = create_repair_repository(settings=local_settings)

    assert repository.repository_path.name == "repair_repository.json"
    assert repository.repository_path.parent.name == "repairs"


def test_local_environment_accepts_custom_repository_path(
    local_settings,
    tmp_path,
):
    repository_path = tmp_path / "custom" / "repairs.json"

    repository = create_repair_repository(
        settings=local_settings,
        repository_path=repository_path,
    )

    assert isinstance(repository, RepairRepository)
    assert repository.repository_path == repository_path
    assert repository.repository_path.parent.exists()


def test_aws_environment_requires_table_name(
    aws_settings,
    monkeypatch,
    s3_provider,
):
    aws_settings.dynamodb_repair_table = None
    monkeypatch.delenv("DYNAMODB_REPAIR_TABLE", raising=False)

    with pytest.raises(ValueError, match="DYNAMODB_REPAIR_TABLE"):
        create_repair_repository(
            settings=aws_settings,
            storage_provider=s3_provider,
        )


def test_aws_environment_requires_s3_bucket(aws_settings):
    aws_settings.s3_bucket_name = None

    with pytest.raises(ValueError, match="S3_BUCKET_NAME"):
        create_repair_repository(
            settings=aws_settings,
            dynamodb_table=MagicMock(),
        )


def test_aws_environment_uses_injected_table_and_storage_provider(
    aws_settings,
    s3_provider,
):
    table = MagicMock()

    repository = create_repair_repository(
        settings=aws_settings,
        dynamodb_table=table,
        storage_provider=s3_provider,
    )

    assert isinstance(repository, DynamoDBRepairRepository)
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

    repository = create_repair_repository(
        settings=aws_settings,
        dynamodb_resource=resource,
        storage_provider=s3_provider,
    )

    resource.Table.assert_called_once_with("banking-repair-proposals")
    assert isinstance(repository, DynamoDBRepairRepository)
    assert repository.table is table


def test_explicit_table_name_takes_precedence(
    aws_settings,
    s3_provider,
):
    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table

    repository = create_repair_repository(
        settings=aws_settings,
        dynamodb_resource=resource,
        storage_provider=s3_provider,
        table_name="custom-repair-table",
    )

    resource.Table.assert_called_once_with("custom-repair-table")
    assert isinstance(repository, DynamoDBRepairRepository)
    assert repository.table is table


def test_aws_environment_uses_injected_document_store(
    aws_settings,
    s3_provider,
):
    table = MagicMock()
    document_store = S3JsonDocumentStore(
        storage_provider=s3_provider,
        prefix="custom-repair-documents",
    )

    repository = create_repair_repository(
        settings=aws_settings,
        dynamodb_table=table,
        document_store=document_store,
    )

    assert isinstance(repository, DynamoDBRepairRepository)
    assert repository.document_store is document_store


def test_aws_environment_rejects_non_s3_storage_provider(aws_settings):
    with pytest.raises(TypeError, match="S3StorageProvider"):
        create_repair_repository(
            settings=aws_settings,
            dynamodb_table=MagicMock(),
            storage_provider=MagicMock(),
        )


def test_aws_environment_requires_s3_provider_when_document_store_missing(
    aws_settings,
):
    aws_settings.s3_bucket_name = None

    with pytest.raises(ValueError, match="S3_BUCKET_NAME"):
        create_repair_repository(
            settings=aws_settings,
            dynamodb_table=MagicMock(),
        )


def test_unsupported_environment_is_rejected():
    settings = SimpleNamespace(app_env="invalid")

    with pytest.raises(ValueError, match="Unsupported"):
        create_repair_repository(settings=settings)


def test_local_mode_does_not_create_aws_resources(
    local_settings,
    monkeypatch,
    tmp_path,
):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("AWS resource creation should not occur in local mode.")

    monkeypatch.setattr(
        "src.code_repair.repair_repository_factory.create_storage_provider",
        fail_if_called,
    )

    monkeypatch.setattr(
        "src.code_repair.repair_repository_factory.boto3.Session",
        fail_if_called,
    )

    repository = create_repair_repository(
        settings=local_settings,
        repository_path=tmp_path / "local-repairs.json",
    )

    assert isinstance(repository, RepairRepository)
    assert repository.repository_path == tmp_path / "local-repairs.json"


def test_aws_environment_uses_injected_document_store_without_s3_bucket(
    aws_settings,
    s3_provider,
):
    aws_settings.s3_bucket_name = None
    document_store = S3JsonDocumentStore(
        storage_provider=s3_provider,
        prefix="injected-documents",
    )

    repository = create_repair_repository(
        settings=aws_settings,
        dynamodb_table=MagicMock(),
        document_store=document_store,
    )

    assert isinstance(repository, DynamoDBRepairRepository)
    assert repository.document_store is document_store
