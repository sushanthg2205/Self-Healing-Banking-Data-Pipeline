"""DynamoDB metadata and S3 document repository for repair proposals."""

import logging
from typing import Any
from uuid import uuid4

from botocore.exceptions import ClientError

from src.code_repair.repair_repository import (
    RepairConcurrencyError,
    RepairRepository,
    RepairRepositoryError,
)
from src.storage.json_document_store import S3JsonDocumentStore

logger = logging.getLogger(__name__)


class DynamoDBRepairRepositoryError(RepairRepositoryError):
    """Raised when DynamoDB repair persistence fails."""


class DynamoDBRepairRepository:
    """Persist repair metadata in DynamoDB and complete records in S3.

    DynamoDB table partition key:
        repair_id (String)

    DynamoDB stores small metadata and the S3 document identifier.
    Complete repair proposals, including code patches, are stored in S3.
    """

    REQUIRED_METADATA_FIELDS = {
        "repair_id",
        "version",
        "incident_id",
        "status",
        "created_at",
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
        return error.response.get("Error", {}).get("Code") == ("ConditionalCheckFailedException")

    @classmethod
    def _validate_metadata(cls, metadata: Any) -> dict[str, Any]:
        """Validate a DynamoDB repair metadata record."""
        if not isinstance(metadata, dict):
            raise DynamoDBRepairRepositoryError(
                "DynamoDB returned an invalid repair metadata record."
            )

        missing = cls.REQUIRED_METADATA_FIELDS - metadata.keys()

        if missing:
            raise DynamoDBRepairRepositoryError(
                f"Repair metadata is missing fields: {sorted(missing)}"
            )

        version = metadata["version"]

        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise DynamoDBRepairRepositoryError("DynamoDB returned an invalid repair version.")

        for field_name in (
            "repair_id",
            "incident_id",
            "status",
            "created_at",
            "document_id",
        ):
            if not isinstance(metadata[field_name], str) or not metadata[field_name].strip():
                raise DynamoDBRepairRepositoryError(f"DynamoDB returned an invalid {field_name}.")

        return dict(metadata)

    def _get_metadata(self, repair_id: str) -> dict[str, Any] | None:
        """Retrieve repair metadata using a strongly consistent read."""
        try:
            response = self.table.get_item(
                Key={"repair_id": repair_id},
                ConsistentRead=True,
            )
        except Exception as error:
            raise DynamoDBRepairRepositoryError(
                f"Could not retrieve repair metadata: {repair_id}."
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
                "Could not clean up orphan repair S3 document %s.", document_id, exc_info=True
            )

    def save(self, proposal: Any) -> dict[str, Any]:
        """Create or update a proposal using conditional version checks."""
        record = RepairRepository._serialize(proposal)

        if not isinstance(record, dict):
            raise RepairRepositoryError("A repair proposal must serialize to a dictionary.")

        repair_id = record.get("repair_id")

        if not isinstance(repair_id, str) or not repair_id.strip():
            raise RepairRepositoryError("A repair proposal must have a valid repair_id.")

        expected_version = RepairRepository._validate_version(record.get("version", 0))

        current = self._get_metadata(repair_id)

        if current is None:
            if expected_version != 0:
                raise RepairConcurrencyError(
                    f"Repair {repair_id} does not exist; expected version 0."
                )

            new_version = 1

        else:
            current_version = current["version"]

            if expected_version != current_version:
                raise RepairConcurrencyError(
                    f"Stale repair update for {repair_id}: "
                    f"expected version {expected_version}, "
                    f"current version {current_version}."
                )

            new_version = current_version + 1

        record["version"] = new_version

        # Use a unique document for each write so a losing concurrent
        # writer cannot overwrite the winning writer's S3 document.
        document_id = f"repdoc-{uuid4().hex}"

        try:
            self.document_store.save(document_id, record)
        except Exception as error:
            raise DynamoDBRepairRepositoryError(
                f"Could not write repair document for {repair_id}."
            ) from error

        metadata = {
            "repair_id": repair_id,
            "version": new_version,
            "incident_id": record["incident_id"],
            "status": record["status"],
            "created_at": record["created_at"],
            "document_id": document_id,
        }

        try:
            if current is None:
                self.table.put_item(
                    Item=metadata,
                    ConditionExpression="attribute_not_exists(#repair_id)",
                    ExpressionAttributeNames={
                        "#repair_id": "repair_id",
                    },
                )
            else:
                self.table.update_item(
                    Key={"repair_id": repair_id},
                    UpdateExpression=(
                        "SET #version = :new_version, "
                        "#incident_id = :incident_id, "
                        "#status = :status, "
                        "#created_at = :created_at, "
                        "#document_id = :document_id"
                    ),
                    ConditionExpression="#version = :expected_version",
                    ExpressionAttributeNames={
                        "#version": "version",
                        "#incident_id": "incident_id",
                        "#status": "status",
                        "#created_at": "created_at",
                        "#document_id": "document_id",
                    },
                    ExpressionAttributeValues={
                        ":new_version": new_version,
                        ":expected_version": expected_version,
                        ":incident_id": record["incident_id"],
                        ":status": record["status"],
                        ":created_at": record["created_at"],
                        ":document_id": document_id,
                    },
                    ReturnValues="ALL_NEW",
                )

        except ClientError as error:
            if self._is_conditional_failure(error):
                self._cleanup_orphan_document(document_id)
                raise RepairConcurrencyError(
                    f"Concurrent repair update rejected for {repair_id}."
                ) from error

            raise DynamoDBRepairRepositoryError(
                f"Could not persist repair metadata: {repair_id}."
            ) from error

        except Exception as error:
            raise DynamoDBRepairRepositoryError(
                f"Could not persist repair metadata: {repair_id}."
            ) from error

        if hasattr(proposal, "version"):
            proposal.version = new_version

        return record

    def save_many(self, proposals: list[Any]) -> int:
        """Save multiple proposals with individual version checks."""
        saved_count = 0

        for proposal in proposals:
            self.save(proposal)
            saved_count += 1

        return saved_count

    def get(self, repair_id: str) -> dict[str, Any] | None:
        """Retrieve a complete repair proposal by its ID."""
        if not isinstance(repair_id, str) or not repair_id.strip():
            raise ValueError("repair_id must be a non-empty string.")

        metadata = self._get_metadata(repair_id)

        if metadata is None:
            return None

        try:
            record = self.document_store.get(metadata["document_id"])
        except Exception as error:
            raise DynamoDBRepairRepositoryError(
                f"Could not retrieve repair document: {repair_id}."
            ) from error

        if not isinstance(record, dict):
            raise DynamoDBRepairRepositoryError(f"Repair document is invalid: {repair_id}.")

        normalized = RepairRepository._serialize(record)

        if normalized.get("repair_id") != repair_id:
            raise DynamoDBRepairRepositoryError(f"Repair document ID mismatch: {repair_id}.")

        if normalized.get("version") != metadata["version"]:
            raise DynamoDBRepairRepositoryError(f"Repair document version mismatch: {repair_id}.")

        return normalized

    def list_all(
        self,
        status: str | None = None,
        incident_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List proposals with optional status or incident filters."""
        if status is not None:
            if not isinstance(status, str) or not status.strip():
                raise ValueError("status must be a non-empty string.")

            normalized_status = status.strip().upper()
        else:
            normalized_status = None

        if incident_id is not None:
            if not isinstance(incident_id, str) or not incident_id.strip():
                raise ValueError("incident_id must be a non-empty string.")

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
                    raise DynamoDBRepairRepositoryError(
                        "DynamoDB returned invalid repair scan results."
                    )

                metadata_records.extend(self._validate_metadata(item) for item in items)

                exclusive_start_key = response.get("LastEvaluatedKey")

                if not exclusive_start_key:
                    break

        except DynamoDBRepairRepositoryError:
            raise
        except Exception as error:
            raise DynamoDBRepairRepositoryError("Could not list repair metadata.") from error

        results = []

        for metadata in metadata_records:
            if normalized_status is not None and metadata["status"] != normalized_status:
                continue

            if incident_id is not None and metadata["incident_id"] != incident_id:
                continue

            record = self.get(metadata["repair_id"])

            if record is not None:
                results.append(record)

        return sorted(
            results,
            key=lambda item: item["repair_id"],
        )

    def count(self) -> int:
        """Return the total number of persisted repair proposals."""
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
            raise DynamoDBRepairRepositoryError(
                "Could not count persisted repair proposals."
            ) from error

        return total
