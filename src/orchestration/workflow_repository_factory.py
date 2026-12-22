"""Factory for local and AWS workflow repositories."""

from typing import Any

import boto3

from config.settings import Settings
from src.orchestration.dynamodb_workflow_repository import DynamoDBWorkflowRepository
from src.orchestration.workflow_repository import WorkflowRepository
from src.storage.factory import create_storage_provider
from src.storage.json_document_store import S3JsonDocumentStore
from src.storage.providers import S3StorageProvider


def create_workflow_repository(
    settings: Settings | None = None,
    dynamodb_table: Any | None = None,
    dynamodb_resource: Any | None = None,
    table_name: str | None = None,
    storage_provider: S3StorageProvider | None = None,
    s3_client: Any | None = None,
    document_store: S3JsonDocumentStore | None = None,
) -> WorkflowRepository | DynamoDBWorkflowRepository:
    """Create the workflow repository for the configured environment.

    Local mode uses the existing JSON repository.

    AWS mode stores workflow metadata in DynamoDB and complete workflow
    documents in S3. AWS clients and resources can be injected for tests.
    """

    if settings is None:
        settings = Settings.from_env()

    if settings.app_env == "local":
        return WorkflowRepository()

    if settings.app_env != "aws":
        raise ValueError(
            "Unsupported application environment. APP_ENV must be either 'local' or 'aws'."
        )

    resolved_table_name = (table_name or settings.dynamodb_workflow_table or "").strip()

    if dynamodb_table is None and not resolved_table_name:
        raise ValueError("DYNAMODB_WORKFLOW_TABLE must be configured when APP_ENV=aws.")

    if dynamodb_table is None:
        if dynamodb_resource is None:
            session = boto3.Session(
                profile_name=settings.aws_profile or None,
                region_name=settings.aws_region,
            )
            dynamodb_resource = session.resource(
                "dynamodb",
                region_name=settings.aws_region,
            )

        dynamodb_table = dynamodb_resource.Table(resolved_table_name)

    if document_store is None:
        if storage_provider is None:
            if not settings.s3_bucket_name:
                raise ValueError("S3_BUCKET_NAME must be configured when APP_ENV=aws.")

            storage_provider = create_storage_provider(
                settings=settings,
                s3_client=s3_client,
            )

        if not isinstance(storage_provider, S3StorageProvider):
            raise TypeError("AWS workflow persistence requires an S3StorageProvider.")

        document_store = S3JsonDocumentStore(
            storage_provider=storage_provider,
            prefix=settings.s3_recovery_document_prefix,
        )

    return DynamoDBWorkflowRepository(
        table=dynamodb_table,
        document_store=document_store,
    )
