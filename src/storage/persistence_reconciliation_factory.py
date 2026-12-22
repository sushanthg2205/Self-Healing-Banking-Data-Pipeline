"""Factory for local JSON and AWS persistence reconciliation."""

from typing import Any

from config.settings import Settings
from src.code_repair.dynamodb_repair_repository import DynamoDBRepairRepository
from src.code_repair.repair_repository import RepairRepository
from src.code_repair.repair_repository_factory import create_repair_repository
from src.orchestration.dynamodb_workflow_repository import (
    DynamoDBWorkflowRepository,
)
from src.orchestration.workflow_repository import WorkflowRepository
from src.orchestration.workflow_repository_factory import (
    create_workflow_repository,
)
from src.storage.local_json_reconciliation import LocalJsonReconciler
from src.storage.persistence_reconciliation import (
    PersistenceReconciliationError,
    S3DynamoDBReconciler,
)


def create_persistence_reconciler(
    repository_type: str,
    settings: Settings | None = None,
    repository: Any | None = None,
    repository_options: dict[str, Any] | None = None,
) -> LocalJsonReconciler | S3DynamoDBReconciler:
    """Create a read-only reconciler for the configured repository backend.

    Local JSON repositories are checked without modifying their files.
    AWS DynamoDB repositories are reconciled against their S3 documents.
    An injected repository is reused rather than creating another one.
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

    if repository_type == "workflow":
        local_type = WorkflowRepository
        aws_type = DynamoDBWorkflowRepository
        aws_name = "DynamoDBWorkflowRepository"
    else:
        local_type = RepairRepository
        aws_type = DynamoDBRepairRepository
        aws_name = "DynamoDBRepairRepository"

    if isinstance(repository, local_type):
        return LocalJsonReconciler(
            repository=repository,
            repository_type=repository_type,
        )

    if isinstance(repository, aws_type):
        return S3DynamoDBReconciler(
            table=repository.table,
            document_store=repository.document_store,
            repository_type=repository_type,
        )

    raise PersistenceReconciliationError(
        f"{repository_type} reconciliation requires either {local_type.__name__} or {aws_name}."
    )
