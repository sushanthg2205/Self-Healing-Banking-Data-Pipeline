"""DynamoDB metadata and S3 document repository for banking workflows."""

import logging
from typing import Any
from uuid import uuid4

from botocore.exceptions import ClientError

from src.orchestration.workflow_repository import (
    WorkflowConcurrencyError,
    WorkflowRepository,
    WorkflowRepositoryError,
)
from src.storage.json_document_store import S3JsonDocumentStore

logger = logging.getLogger(__name__)


class DynamoDBWorkflowRepositoryError(WorkflowRepositoryError):
    """Raised when DynamoDB workflow persistence fails."""


class DynamoDBWorkflowRepository:
    """Persist workflow metadata in DynamoDB and complete records in S3.

    DynamoDB table partition key:
        workflow_id (String)

    DynamoDB stores only small metadata and the S3 document identifier.
    Complete workflow records are stored as separate S3 JSON documents.
    """

    REQUIRED_METADATA_FIELDS = {
        "workflow_id",
        "version",
        "batch_id",
        "status",
        "created_at",
        "updated_at",
        "document_id",
    }

    def __init__(
        self,
        table: Any,
        document_store: S3JsonDocumentStore,
    ) -> None:
        required_methods = ("get_item", "put_item", "update_item", "scan")

        for method_name in required_methods:
            if not callable(getattr(table, method_name, None)):
                raise ValueError(f"DynamoDB table must support {method_name}.")

        if not isinstance(document_store, S3JsonDocumentStore):
            raise TypeError("document_store must be an S3JsonDocumentStore.")

        self.table = table
        self.document_store = document_store

    @staticmethod
    def _is_conditional_failure(error: ClientError) -> bool:
        """Return whether an AWS error represents a failed condition."""
        return error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"

    @classmethod
    def _validate_metadata(cls, metadata: Any) -> dict[str, Any]:
        """Validate a DynamoDB workflow metadata record."""
        if not isinstance(metadata, dict):
            raise DynamoDBWorkflowRepositoryError(
                "DynamoDB returned an invalid workflow metadata record."
            )

        missing = cls.REQUIRED_METADATA_FIELDS - metadata.keys()

        if missing:
            raise DynamoDBWorkflowRepositoryError(
                f"Workflow metadata is missing fields: {sorted(missing)}"
            )

        version = metadata["version"]

        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise DynamoDBWorkflowRepositoryError("DynamoDB returned an invalid workflow version.")

        for field_name in (
            "workflow_id",
            "batch_id",
            "status",
            "created_at",
            "updated_at",
            "document_id",
        ):
            if not isinstance(metadata[field_name], str) or not metadata[field_name].strip():
                raise DynamoDBWorkflowRepositoryError(f"DynamoDB returned an invalid {field_name}.")

        return dict(metadata)

    def _get_metadata(self, workflow_id: str) -> dict[str, Any] | None:
        """Retrieve workflow metadata using a strongly consistent read."""
        try:
            response = self.table.get_item(
                Key={"workflow_id": workflow_id},
                ConsistentRead=True,
            )
        except Exception as error:
            raise DynamoDBWorkflowRepositoryError(
                f"Could not retrieve workflow metadata: {workflow_id}."
            ) from error

        metadata = response.get("Item")

        if metadata is None:
            return None

        return self._validate_metadata(metadata)

    def _cleanup_orphan_document(self, document_id: str) -> None:
        """Best-effort cleanup after a definite conditional-write failure."""
        try:
            self.document_store.delete(document_id)
        except Exception:
            logger.warning(
                "Could not clean up orphan workflow S3 document %s.", document_id, exc_info=True
            )

    def save(self, workflow: Any) -> dict[str, Any]:
        """Create or update a workflow using conditional version checks."""
        record = WorkflowRepository._normalize(workflow)
        workflow_id = record["workflow_id"]
        expected_version = record["version"]

        if isinstance(expected_version, bool) or not isinstance(expected_version, int):
            raise WorkflowRepositoryError("Workflow version must be an integer.")

        if expected_version < 0:
            raise WorkflowRepositoryError("Workflow version must be a non-negative integer.")

        current = self._get_metadata(workflow_id)

        if current is None:
            if expected_version != 0:
                raise WorkflowConcurrencyError(
                    f"Workflow {workflow_id} does not exist; expected version 0."
                )
            new_version = 1
        else:
            current_version = current["version"]

            if expected_version != current_version:
                raise WorkflowConcurrencyError(
                    f"Stale workflow update for {workflow_id}: "
                    f"expected version {expected_version}, "
                    f"current version {current_version}."
                )

            new_version = current_version + 1

        record["version"] = new_version

        # Each write receives a unique document ID. A concurrent losing
        # writer cannot overwrite the winning writer's S3 document.
        document_id = f"wfdoc-{uuid4().hex}"

        try:
            self.document_store.save(document_id, record)
        except Exception as error:
            raise DynamoDBWorkflowRepositoryError(
                f"Could not write workflow document for {workflow_id}."
            ) from error

        metadata = {
            "workflow_id": workflow_id,
            "version": new_version,
            "batch_id": record["batch_id"],
            "status": record["status"],
            "created_at": record["created_at"],
            "updated_at": record["updated_at"],
            "document_id": document_id,
        }

        try:
            if current is None:
                self.table.put_item(
                    Item=metadata,
                    ConditionExpression="attribute_not_exists(#workflow_id)",
                    ExpressionAttributeNames={
                        "#workflow_id": "workflow_id",
                    },
                )
            else:
                self.table.update_item(
                    Key={"workflow_id": workflow_id},
                    UpdateExpression=(
                        "SET #version = :new_version, "
                        "#batch_id = :batch_id, "
                        "#status = :status, "
                        "#created_at = :created_at, "
                        "#updated_at = :updated_at, "
                        "#document_id = :document_id"
                    ),
                    ConditionExpression="#version = :expected_version",
                    ExpressionAttributeNames={
                        "#version": "version",
                        "#batch_id": "batch_id",
                        "#status": "status",
                        "#created_at": "created_at",
                        "#updated_at": "updated_at",
                        "#document_id": "document_id",
                    },
                    ExpressionAttributeValues={
                        ":new_version": new_version,
                        ":expected_version": expected_version,
                        ":batch_id": record["batch_id"],
                        ":status": record["status"],
                        ":created_at": record["created_at"],
                        ":updated_at": record["updated_at"],
                        ":document_id": document_id,
                    },
                    ReturnValues="ALL_NEW",
                )

        except ClientError as error:
            if self._is_conditional_failure(error):
                self._cleanup_orphan_document(document_id)
                raise WorkflowConcurrencyError(
                    f"Concurrent workflow update rejected for {workflow_id}."
                ) from error

            raise DynamoDBWorkflowRepositoryError(
                f"Could not persist workflow metadata: {workflow_id}."
            ) from error

        except Exception as error:
            raise DynamoDBWorkflowRepositoryError(
                f"Could not persist workflow metadata: {workflow_id}."
            ) from error

        if hasattr(workflow, "version"):
            workflow.version = new_version

        return record

    def get(self, workflow_id: str) -> dict[str, Any] | None:
        """Retrieve a complete workflow record by ID."""
        if not isinstance(workflow_id, str) or not workflow_id.strip():
            raise ValueError("Workflow ID is required.")

        metadata = self._get_metadata(workflow_id)

        if metadata is None:
            return None

        try:
            record = self.document_store.get(metadata["document_id"])
        except Exception as error:
            raise DynamoDBWorkflowRepositoryError(
                f"Could not retrieve workflow document: {workflow_id}."
            ) from error

        normalized = WorkflowRepository._normalize(record)

        if normalized["workflow_id"] != workflow_id:
            raise DynamoDBWorkflowRepositoryError(f"Workflow document ID mismatch: {workflow_id}.")

        if normalized["version"] != metadata["version"]:
            raise DynamoDBWorkflowRepositoryError(
                f"Workflow document version mismatch: {workflow_id}."
            )

        return normalized

    def list_all(
        self,
        status: str | None = None,
        batch_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List workflows with optional status and batch filters."""
        if status is not None:
            from src.orchestration.models import WorkflowStatus

            try:
                normalized_status = WorkflowStatus(status.upper()).value
            except (AttributeError, ValueError) as error:
                raise ValueError(f"Unsupported workflow status: {status}") from error
        else:
            normalized_status = None

        metadata_records = []
        exclusive_start_key = None

        try:
            while True:
                arguments = {"ConsistentRead": True}

                if exclusive_start_key is not None:
                    arguments["ExclusiveStartKey"] = exclusive_start_key

                response = self.table.scan(**arguments)
                items = response.get("Items", [])

                if not isinstance(items, list):
                    raise DynamoDBWorkflowRepositoryError(
                        "DynamoDB returned invalid workflow scan results."
                    )

                metadata_records.extend(self._validate_metadata(item) for item in items)

                exclusive_start_key = response.get("LastEvaluatedKey")

                if not exclusive_start_key:
                    break

        except DynamoDBWorkflowRepositoryError:
            raise
        except Exception as error:
            raise DynamoDBWorkflowRepositoryError("Could not list workflow metadata.") from error

        results = []

        for metadata in metadata_records:
            if normalized_status is not None and metadata["status"] != normalized_status:
                continue

            if batch_id is not None and metadata["batch_id"] != batch_id:
                continue

            record = self.get(metadata["workflow_id"])

            if record is not None:
                results.append(record)

        return sorted(
            results,
            key=lambda item: item["created_at"],
            reverse=True,
        )

    def count(self) -> int:
        """Return the total number of persisted workflows."""
        total = 0
        exclusive_start_key = None

        try:
            while True:
                arguments = {
                    "Select": "COUNT",
                    "ConsistentRead": True,
                }

                if exclusive_start_key is not None:
                    arguments["ExclusiveStartKey"] = exclusive_start_key

                response = self.table.scan(**arguments)
                total += response.get("Count", 0)
                exclusive_start_key = response.get("LastEvaluatedKey")

                if not exclusive_start_key:
                    break

        except Exception as error:
            raise DynamoDBWorkflowRepositoryError("Could not count persisted workflows.") from error

        return total
