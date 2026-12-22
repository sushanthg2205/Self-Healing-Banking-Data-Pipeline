"""Read-only reconciliation of DynamoDB metadata and S3 JSON documents."""

import logging
from collections import Counter
from typing import Any

from src.storage.json_document_store import S3JsonDocumentStore

logger = logging.getLogger(__name__)


class PersistenceReconciliationError(RuntimeError):
    """Raised when reconciliation configuration is invalid."""


class S3DynamoDBReconciler:
    """Compare DynamoDB metadata references with S3 document objects.

    This service is strictly read-only. It never creates, updates, or deletes
    DynamoDB records or S3 objects.
    """

    CONFIGURATION = {
        "workflow": {
            "id_field": "workflow_id",
            "document_prefix": "wfdoc-",
            "required_fields": {
                "workflow_id",
                "version",
                "batch_id",
                "status",
                "created_at",
                "updated_at",
                "document_id",
            },
        },
        "repair": {
            "id_field": "repair_id",
            "document_prefix": "repdoc-",
            "required_fields": {
                "repair_id",
                "version",
                "incident_id",
                "status",
                "created_at",
                "document_id",
            },
        },
    }

    def __init__(
        self,
        table: Any,
        document_store: S3JsonDocumentStore,
        repository_type: str,
    ) -> None:
        if not isinstance(document_store, S3JsonDocumentStore):
            raise TypeError("document_store must be an S3JsonDocumentStore.")

        if not callable(getattr(table, "scan", None)):
            raise PersistenceReconciliationError("DynamoDB table must support scan.")

        if repository_type not in self.CONFIGURATION:
            raise PersistenceReconciliationError("repository_type must be workflow or repair.")

        self.table = table
        self.document_store = document_store
        self.repository_type = repository_type
        self.config = self.CONFIGURATION[repository_type]

    def _scan_metadata(self) -> tuple[list[dict[str, Any]], list[str]]:
        """Read all metadata pages and collect individual metadata errors."""
        records = []
        errors = []
        exclusive_start_key = None

        while True:
            arguments = {"ConsistentRead": True}

            if exclusive_start_key is not None:
                arguments["ExclusiveStartKey"] = exclusive_start_key

            try:
                response = self.table.scan(**arguments)
            except Exception as error:
                errors.append(f"DynamoDB scan failed: {type(error).__name__}: {error}")
                break

            if not isinstance(response, dict):
                errors.append("DynamoDB returned an invalid scan response.")
                break

            items = response.get("Items", [])

            if not isinstance(items, list):
                errors.append("DynamoDB returned invalid metadata items.")
                break

            records.extend(items)
            next_key = response.get("LastEvaluatedKey")

            if not next_key:
                break

            if next_key == exclusive_start_key:
                errors.append("DynamoDB scan pagination did not advance.")
                break

            exclusive_start_key = next_key

        return records, errors

    def _validate_record(
        self,
        record: Any,
        index: int,
    ) -> tuple[str | None, str | None]:
        """Return the referenced document ID or a descriptive error."""
        if not isinstance(record, dict):
            return None, f"Metadata record {index} is not a dictionary."

        missing = self.config["required_fields"] - record.keys()

        if missing:
            return (
                None,
                f"Metadata record {index} is missing fields: {sorted(missing)}.",
            )

        id_field = self.config["id_field"]
        entity_id = record[id_field]
        document_id = record["document_id"]
        version = record["version"]

        if not isinstance(entity_id, str) or not entity_id.strip():
            return None, f"Metadata record {index} has an invalid {id_field}."

        if not isinstance(document_id, str) or not document_id.strip():
            return None, f"Metadata record {index} has an invalid document_id."

        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            return None, f"Metadata record {index} has an invalid version."

        expected_prefix = self.config["document_prefix"]

        if not document_id.startswith(expected_prefix):
            return (
                None,
                f"Metadata record {index} references a document with "
                f"the wrong type prefix: {document_id}.",
            )

        try:
            self.document_store._validate_document_id(document_id)
        except (TypeError, ValueError):
            return (
                None,
                f"Metadata record {index} has an invalid document_id: {document_id}.",
            )

        return document_id, None

    def _classify_s3_keys(
        self,
        raw_keys: list[str],
    ) -> tuple[set[str], list[str]]:
        """Identify this repository's documents and malformed S3 keys."""
        base_prefix = f"{self.document_store.prefix}/"
        expected_prefix = self.config["document_prefix"]
        other_prefix = "repdoc-" if expected_prefix == "wfdoc-" else "wfdoc-"

        document_ids = set()
        malformed_keys = []

        for key in raw_keys:
            if not isinstance(key, str) or not key.startswith(base_prefix):
                malformed_keys.append(str(key))
                continue

            relative_key = key[len(base_prefix) :]

            if "/" in relative_key:
                malformed_keys.append(key)
                continue

            if not relative_key.endswith(".json"):
                malformed_keys.append(key)
                continue

            document_id = relative_key[:-5]

            # The shared S3 prefix can contain valid documents belonging
            # to the other repository. Those are not malformed.
            if document_id.startswith(other_prefix):
                continue

            if not document_id.startswith(expected_prefix):
                malformed_keys.append(key)
                continue

            try:
                normalized_id = self.document_store._validate_document_id(document_id)
            except (TypeError, ValueError):
                malformed_keys.append(key)
                continue

            document_ids.add(normalized_id)

        return document_ids, sorted(set(malformed_keys))

    def reconcile(self) -> dict[str, Any]:
        """Return a read-only comparison report."""
        metadata_records, errors = self._scan_metadata()

        references = []
        for index, record in enumerate(metadata_records, start=1):
            document_id, error = self._validate_record(record, index)

            if error:
                errors.append(error)
            elif document_id is not None:
                references.append(document_id)

        try:
            raw_keys = self.document_store.list_document_keys()
        except Exception as error:
            raw_keys = []
            errors.append(f"S3 object listing failed: {type(error).__name__}: {error}")

        s3_document_ids, malformed_keys = self._classify_s3_keys(raw_keys)

        reference_counts = Counter(references)
        referenced_ids = set(references)

        missing_document_ids = sorted(referenced_ids - s3_document_ids)
        orphan_document_ids = sorted(s3_document_ids - referenced_ids)

        duplicate_document_references = {
            document_id: count
            for document_id, count in sorted(reference_counts.items())
            if count > 1
        }

        return {
            "repository_type": self.repository_type,
            "scanned_metadata_count": len(metadata_records),
            "valid_metadata_count": len(references),
            "scanned_s3_object_count": len(raw_keys),
            "recognized_s3_document_count": len(s3_document_ids),
            "orphan_document_ids": orphan_document_ids,
            "missing_document_ids": missing_document_ids,
            "malformed_object_keys": malformed_keys,
            "duplicate_document_references": duplicate_document_references,
            "errors": errors,
            "is_clean": not any(
                (
                    orphan_document_ids,
                    missing_document_ids,
                    malformed_keys,
                    duplicate_document_references,
                    errors,
                )
            ),
            "read_only": True,
            "consistency_note": (
                "Best-effort reconciliation. DynamoDB scan pages and S3 listing "
                "are not one cross-service transactional snapshot. Concurrent "
                "writes can affect the report."
            ),
        }
