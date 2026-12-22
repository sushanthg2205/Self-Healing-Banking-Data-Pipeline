"""Tests for the persistence reconciliation factory."""

from unittest.mock import MagicMock

import pytest

from src.code_repair.dynamodb_repair_repository import DynamoDBRepairRepository
from src.code_repair.repair_repository import RepairRepository
from src.orchestration.dynamodb_workflow_repository import (
    DynamoDBWorkflowRepository,
)
from src.orchestration.workflow_repository import WorkflowRepository
from src.storage.json_document_store import S3JsonDocumentStore
from src.storage.persistence_reconciliation import (
    PersistenceReconciliationError,
    S3DynamoDBReconciler,
)
from src.storage.persistence_reconciliation_factory import (
    create_persistence_reconciler,
)
from src.storage.providers import S3StorageProvider


@pytest.fixture
def aws_dependencies():
    """Create AWS repository objects backed by test doubles."""
    table = MagicMock()
    table.scan.return_value = {"Items": []}

    s3_client = MagicMock()
    storage_provider = S3StorageProvider(
        bucket_name="test-banking-bucket",
        region_name="ap-south-1",
        client=s3_client,
    )
    document_store = S3JsonDocumentStore(
        storage_provider=storage_provider,
        prefix="banking-recovery",
    )

    return table, document_store


def test_workflow_factory_creates_reconciler(
    aws_dependencies,
    monkeypatch,
):
    table, document_store = aws_dependencies
    repository = DynamoDBWorkflowRepository(table, document_store)
    settings = MagicMock()
    factory_calls = []

    def fake_factory(**kwargs):
        factory_calls.append(kwargs)
        return repository

    monkeypatch.setattr(
        "src.storage.persistence_reconciliation_factory.create_workflow_repository",
        fake_factory,
    )

    result = create_persistence_reconciler(
        repository_type="workflow",
        settings=settings,
    )

    assert isinstance(result, S3DynamoDBReconciler)
    assert result.repository_type == "workflow"
    assert result.table is table
    assert result.document_store is document_store
    assert factory_calls == [{"settings": settings}]


def test_repair_factory_creates_reconciler(
    aws_dependencies,
    monkeypatch,
):
    table, document_store = aws_dependencies
    repository = DynamoDBRepairRepository(table, document_store)
    settings = MagicMock()
    factory_calls = []

    def fake_factory(**kwargs):
        factory_calls.append(kwargs)
        return repository

    monkeypatch.setattr(
        "src.storage.persistence_reconciliation_factory.create_repair_repository",
        fake_factory,
    )

    result = create_persistence_reconciler(
        repository_type="repair",
        settings=settings,
    )

    assert isinstance(result, S3DynamoDBReconciler)
    assert result.repository_type == "repair"
    assert result.table is table
    assert result.document_store is document_store
    assert factory_calls == [{"settings": settings}]


def test_injected_workflow_repository_reuses_existing_dependencies(
    aws_dependencies,
    monkeypatch,
):
    table, document_store = aws_dependencies
    repository = DynamoDBWorkflowRepository(table, document_store)

    def unexpected_factory(**kwargs):
        pytest.fail("Repository factory should not be called.")

    monkeypatch.setattr(
        "src.storage.persistence_reconciliation_factory.create_workflow_repository",
        unexpected_factory,
    )

    result = create_persistence_reconciler(
        repository_type="workflow",
        repository=repository,
    )

    assert result.table is repository.table
    assert result.document_store is repository.document_store


def test_repository_options_are_forwarded_to_factory(
    aws_dependencies,
    monkeypatch,
):
    table, document_store = aws_dependencies
    repository = DynamoDBWorkflowRepository(table, document_store)
    options = {"dynamodb_table": table, "document_store": document_store}
    captured = {}

    def fake_factory(**kwargs):
        captured.update(kwargs)
        return repository

    monkeypatch.setattr(
        "src.storage.persistence_reconciliation_factory.create_workflow_repository",
        fake_factory,
    )

    result = create_persistence_reconciler(
        repository_type="workflow",
        repository_options=options,
    )

    assert result.table is table
    assert captured == options


@pytest.mark.parametrize("repository_type", ["", "unknown", "WORKFLOW"])
def test_invalid_repository_type_is_rejected(repository_type):
    with pytest.raises(
        PersistenceReconciliationError,
        match="workflow or repair",
    ):
        create_persistence_reconciler(repository_type=repository_type)


@pytest.mark.parametrize(
    ("repository_type", "local_repository"),
    [
        ("workflow", WorkflowRepository()),
        ("repair", RepairRepository()),
    ],
)
def test_local_repository_creates_local_reconciler(
    repository_type,
    local_repository,
):
    from src.storage.local_json_reconciliation import LocalJsonReconciler

    result = create_persistence_reconciler(
        repository_type=repository_type,
        repository=local_repository,
    )

    assert isinstance(result, LocalJsonReconciler)
    assert result.repository is local_repository
    assert result.repository_type == repository_type


def test_wrong_aws_repository_type_is_rejected(aws_dependencies):
    table, document_store = aws_dependencies
    repair_repository = DynamoDBRepairRepository(table, document_store)

    with pytest.raises(
        PersistenceReconciliationError,
        match="DynamoDBWorkflowRepository",
    ):
        create_persistence_reconciler(
            repository_type="workflow",
            repository=repair_repository,
        )


def test_factory_uses_repository_options_without_mutating_them(
    aws_dependencies,
    monkeypatch,
):
    table, document_store = aws_dependencies
    repository = DynamoDBRepairRepository(table, document_store)
    options = {"dynamodb_table": table}
    original_options = dict(options)

    monkeypatch.setattr(
        "src.storage.persistence_reconciliation_factory.create_repair_repository",
        lambda **kwargs: repository,
    )

    create_persistence_reconciler(
        repository_type="repair",
        repository_options=options,
    )

    assert options == original_options
