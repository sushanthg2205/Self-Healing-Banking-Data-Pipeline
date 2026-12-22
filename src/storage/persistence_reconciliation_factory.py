"""Factory for DynamoDB and S3 persistence reconciliation."""

from typing import Any

from config.settings import Settings
from src.code_repair.dynamodb_repair_repository import DynamoDBRepairRepository
from src.code_repair.repair_repository_factory import create_repair_repository
from src.orchestration.dynamodb_workflow_repository import (
    DynamoDBWorkflowRepository,
)
from src.orchestration.workflow_repository_factory import (
    create_workflow_repository,
)
from src.storage.persistence_reconciliation import (
    PersistenceReconciliationError,
    S3DynamoDBReconciler,
)


def create_persistence_reconciler(
    repository_type: str,
    settings: Settings | None = None,
    repository: Any | None = None,
    repository_options: dict[str, Any] | None = None,
) -> S3DynamoDBReconciler:
    """Create a read-only reconciler using an existing repository factory.

    An existing repository may be injected to reuse its DynamoDB table
    and S3 document store. Otherwise, the appropriate repository factory
    creates the configured repository.

    Local JSON repositories are intentionally unsupported because this
    reconciler compares DynamoDB metadata with S3 objects.
    """
    if repository_type not in {"workflow", "repair"}:
        raise PersistenceReconciliationError("repository_type must be workflow or repair.")

    if repository is None:
        options = dict(repository_options or {})

        if settings is not None:
            options["settings"] = settings

        if repository_type == "workflow":
            repository = create_workflow_repository(**options)
        else:
            repository = create_repair_repository(**options)

    expected_type = (
        DynamoDBWorkflowRepository if repository_type == "workflow" else DynamoDBRepairRepository
    )

    if not isinstance(repository, expected_type):
        raise PersistenceReconciliationError(
            f"{repository_type} reconciliation requires an AWS "
            f"{expected_type.__name__}; local repositories are not supported."
        )

    return S3DynamoDBReconciler(
        table=repository.table,
        document_store=repository.document_store,
        repository_type=repository_type,
    )
